"""A library file reaches exactly the agents its scope says, and no others.

These are the leak tests: every way a file could reach an agent it should not
— listing, attaching, naming it in instructions, an existing link outliving a
narrowed scope — is asserted closed here.
"""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

from agents.models import Agent
from agents.operations import KNOWLEDGE, OperationService
from knowledge.access import LibraryAccess, Scope, ScopeBlocked
from knowledge.models import KnowledgeSource
from knowledge.service import KnowledgeService
from orgs.models import OrgMember, Organization
from teams.models import Team, TeamMember

User = get_user_model()
Level = KnowledgeSource.Level
Availability = KnowledgeSource.Availability


class LibraryFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.admin = User.objects.create_user(email='ada@acme.test', password='x', name='Ada')
        self.member = User.objects.create_user(email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.admin, role=OrgMember.Role.OWNER)
        OrgMember.objects.create(org=self.org, user=self.member, role=OrgMember.Role.VIEWER)

        self.sales = Team.objects.create(org=self.org, name='Sales', slug='sales')
        self.legal = Team.objects.create(org=self.org, name='Legal', slug='legal')
        TeamMember.objects.create(team=self.sales, user=self.member)

        self.seller = self.agent(self.sales, 'seller')
        self.closer = self.agent(self.sales, 'closer')
        self.lawyer = self.agent(self.legal, 'lawyer')

    def agent(self, team, slug):
        return Agent.objects.create(
            org=self.org, team=team, owner=self.admin, name=slug.title(), slug=slug,
            role=slug, goal='Help', status=Agent.Status.LIVE)

    def file(self, slug, **scope):
        teams = scope.pop('teams', ())
        source = KnowledgeSource.objects.create(
            org=self.org, name=slug, slug=slug, content='x', **scope)
        source.teams.set(teams)
        return source

    def visible(self, agent):
        return set(LibraryAccess.for_agent(agent).values_list('slug', flat=True))


class WhoCanUseAFile(LibraryFixture):

    def test_each_level_reaches_exactly_its_audience(self):
        self.file('handbook')                                       # org, all teams
        self.file('playbook', availability=Availability.SELECTED, teams=[self.sales])
        self.file('pricing', level=Level.TEAM, team=self.sales)
        self.file('notes', level=Level.AGENT, agent=self.seller)

        self.assertEqual(self.visible(self.seller), {'handbook', 'playbook', 'pricing', 'notes'})
        self.assertEqual(self.visible(self.closer), {'handbook', 'playbook', 'pricing'})
        self.assertEqual(self.visible(self.lawyer), {'handbook'})

    def test_inactive_files_reach_nobody(self):
        self.file('old', is_active=False)
        self.assertEqual(self.visible(self.seller), set())

    def test_another_orgs_file_never_appears(self):
        other = Organization.objects.create(name='Other', subdomain='other')
        KnowledgeSource.objects.create(org=other, name='theirs', slug='theirs', content='x')
        self.assertEqual(self.visible(self.seller), set())

    def test_a_level_must_name_its_owner_and_no_other(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            KnowledgeSource.objects.create(org=self.org, name='a', slug='a', level=Level.TEAM)
        with self.assertRaises(IntegrityError), transaction.atomic():
            KnowledgeSource.objects.create(
                org=self.org, name='b', slug='b', level=Level.ORG, team=self.sales)


class AttachingRespectsScope(LibraryFixture):

    def test_a_file_outside_the_agents_scope_cannot_be_attached(self):
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        operation = OperationService.create(self.lawyer, self.admin)
        self.assertIsNone(OperationService.toggle(operation, KNOWLEDGE, pricing.pk))
        self.assertFalse(operation.operation_knowledge_links.exists())

    def test_naming_a_file_in_instructions_does_not_get_round_its_scope(self):
        self.file('pricing', level=Level.TEAM, team=self.sales)
        operation = OperationService.create(self.lawyer, self.admin)
        operation.skill.markdown_body = 'Read {{knowledge:pricing}} first.'
        operation.skill.save()
        OperationService.sync_references(operation)
        self.assertFalse(operation.operation_knowledge_links.exists())

    def test_a_link_that_outlives_its_scope_is_not_used_at_run_time(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.lawyer, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)
        # Narrowed behind the service's back, as a bad migration might.
        KnowledgeSource.objects.filter(pk=handbook.pk).update(availability=Availability.SELECTED)
        self.assertFalse(OperationService.knowledge_for(self.lawyer).exists())


class NarrowingIsBlockedWhileInUse(LibraryFixture):

    def test_narrowing_away_from_a_user_is_refused_and_names_them(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.lawyer, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)

        with self.assertRaises(ScopeBlocked) as caught:
            KnowledgeService.set_scope(handbook, Scope(level=Level.TEAM, team_id=self.sales.pk))
        self.assertEqual(caught.exception.operations, [operation])
        handbook.refresh_from_db()
        self.assertEqual(handbook.level, Level.ORG)

    def test_narrowing_that_keeps_every_user_goes_through(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.seller, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)

        KnowledgeService.set_scope(handbook, Scope(
            level=Level.ORG, availability=Availability.SELECTED,
            team_ids=frozenset({self.sales.pk})))
        self.assertEqual(list(handbook.teams.all()), [self.sales])

    def test_deleting_a_file_in_use_is_refused(self):
        handbook = self.file('handbook')
        operation = OperationService.create(self.seller, self.admin)
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)
        with self.assertRaises(ScopeBlocked):
            KnowledgeService.delete(handbook)
        self.assertTrue(KnowledgeSource.objects.filter(pk=handbook.pk).exists())


class Permissions(LibraryFixture):

    def test_any_team_member_adds_to_their_team_library_only(self):
        self.assertTrue(self.member.has_perm('knowledge.add_to_team_library', self.sales))
        self.assertFalse(self.member.has_perm('knowledge.add_to_team_library', self.legal))

    def test_only_org_admins_add_to_the_org_library(self):
        self.assertTrue(self.admin.has_perm('knowledge.add_to_org_library', self.org))
        self.assertFalse(self.member.has_perm('knowledge.add_to_org_library', self.org))

    def test_org_admins_see_every_teams_files_members_see_their_own(self):
        legal_file = self.file('contracts', level=Level.TEAM, team=self.legal)
        self.assertTrue(self.admin.has_perm('knowledge.view_source', legal_file))
        self.assertFalse(self.member.has_perm('knowledge.view_source', legal_file))

    def test_any_member_of_the_team_manages_a_team_file(self):
        pricing = self.file('pricing', level=Level.TEAM, team=self.sales)
        self.assertTrue(self.member.has_perm('knowledge.edit_source', pricing))
        self.assertTrue(self.member.has_perm('knowledge.delete_source', pricing))
