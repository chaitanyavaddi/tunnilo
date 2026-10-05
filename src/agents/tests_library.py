"""Shared operations: one job, many agents, fixed once.

Asserted here: a linked copy follows its library operation and cannot be
edited out from under it, a save reaches every linked agent (live ones as
"needs republish"), and none of the three sharing rules — team availability,
knowledge readable by the whole audience, no narrowing past a linked agent —
can be got round.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.library import Availability, Level, LibraryOps, LibraryRefused, OpScope
from agents.models import Agent, LibraryOperation
from agents.operations import KNOWLEDGE, OperationService
from knowledge.models import KnowledgeSource
from orgs.models import OrgMember, Organization
from teams.models import Team, TeamMember

User = get_user_model()
HOST = {'host': 'acme.lvh.me:8000'}


class SharedFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.admin = User.objects.create_user(email='ada@acme.test', password='x', name='Ada')
        OrgMember.objects.create(org=self.org, user=self.admin, role=OrgMember.Role.OWNER)
        self.sales = Team.objects.create(org=self.org, name='Sales', slug='sales')
        self.legal = Team.objects.create(org=self.org, name='Legal', slug='legal')
        for team in (self.sales, self.legal):
            TeamMember.objects.create(team=team, user=self.admin, role=TeamMember.Role.ADMIN)
        self.seller = self.agent(self.sales, 'seller')
        self.closer = self.agent(self.sales, 'closer')
        self.lawyer = self.agent(self.legal, 'lawyer')

    def agent(self, team, slug, live=False):
        return Agent.objects.create(
            org=self.org, team=team, owner=self.admin, name=slug.title(), slug=slug, role=slug,
            goal='Help', status=Agent.Status.LIVE if live else Agent.Status.DRAFT)

    def source(self, slug, **scope):
        return KnowledgeSource.objects.create(org=self.org, name=slug, slug=slug, content='x', **scope)

    def shared(self, name='Explain a charge', scope=None, **fields):
        return LibraryOps.create(self.admin, self.org, scope or OpScope(Level.TEAM, self.sales.pk),
                                 name=name, **fields)


class PromoteAndLink(SharedFixture):

    def test_promoting_keeps_the_agent_linked_and_copies_the_job(self):
        operation = OperationService.create(self.seller, self.admin, name='Refunds')
        handbook = self.source('handbook')
        OperationService.toggle(operation, KNOWLEDGE, handbook.pk)
        op = LibraryOps.promote(operation, self.admin, OpScope(Level.ORG))
        operation.refresh_from_db()
        self.assertEqual(operation.library_operation, op)
        self.assertEqual(op.markdown_body, operation.skill.markdown_body)
        self.assertEqual(list(op.knowledge_sources.all()), [handbook])

    def test_promoting_with_knowledge_narrower_than_the_audience_is_refused(self):
        operation = OperationService.create(self.seller, self.admin, name='Pricing')
        pricing = self.source('pricing', level='team', team=self.sales)
        OperationService.toggle(operation, KNOWLEDGE, pricing.pk)
        with self.assertRaises(LibraryRefused):
            LibraryOps.promote(operation, self.admin, OpScope(Level.ORG))
        self.assertFalse(LibraryOperation.objects.exists())

    def test_linking_gives_a_copy_with_the_shared_content(self):
        handbook = self.source('handbook')
        op = self.shared(markdown='## Steps\nCheck the invoice.', description='When a charge is queried')
        LibraryOps.set_knowledge(op, [handbook])
        copy = LibraryOps.link(op, self.closer, self.admin)
        self.assertEqual((copy.name, copy.description), ('Explain a charge', 'When a charge is queried'))
        self.assertIn('Check the invoice.', copy.skill.markdown_body)
        self.assertEqual(list(copy.knowledge_sources.all()), [handbook])

    def test_an_agent_on_another_team_cannot_link_it(self):
        with self.assertRaises(LibraryRefused):
            LibraryOps.link(self.shared(), self.lawyer, self.admin)

    def test_linking_twice_is_refused(self):
        op = self.shared()
        LibraryOps.link(op, self.seller, self.admin)
        with self.assertRaises(LibraryRefused):
            LibraryOps.link(op, self.seller, self.admin)


class FixedOnce(SharedFixture):

    def test_a_save_reaches_every_linked_agent_and_flags_live_ones(self):
        live = self.agent(self.sales, 'live', live=True)
        op = self.shared(markdown='v1')
        copies = [LibraryOps.link(op, a, self.admin) for a in (self.seller, live)]
        live.refresh_from_db()
        live.needs_republish = False
        live.save()

        LibraryOps.save(op, name='Explain any charge', markdown='v2')
        for copy in copies:
            copy.refresh_from_db()
            copy.skill.refresh_from_db()
            self.assertEqual((copy.name, copy.skill.markdown_body), ('Explain any charge', 'v2'))
        live.refresh_from_db()
        self.assertTrue(live.needs_republish)

    def test_a_linked_copy_cannot_be_edited_from_the_agent(self):
        copy = LibraryOps.link(self.shared(markdown='shared'), self.seller, self.admin)
        OperationService.autosave(copy, name='Mine now', markdown='mine')
        copy.refresh_from_db()
        copy.skill.refresh_from_db()
        self.assertEqual((copy.name, copy.skill.markdown_body), ('Explain a charge', 'shared'))
        self.assertIsNone(OperationService.toggle(copy, KNOWLEDGE, self.source('handbook').pk))

    def test_after_detaching_the_copy_is_the_agents_own(self):
        op = self.shared(markdown='shared')
        copy = LibraryOps.detach(LibraryOps.link(op, self.seller, self.admin))
        OperationService.autosave(copy, markdown='mine')
        LibraryOps.save(op, markdown='shared v2')
        copy.skill.refresh_from_db()
        self.assertEqual(copy.skill.markdown_body.strip(), 'mine')

    def test_removing_shared_knowledge_removes_it_from_every_copy(self):
        handbook = self.source('handbook')
        op = self.shared()
        LibraryOps.set_knowledge(op, [handbook])
        copy = LibraryOps.link(op, self.seller, self.admin)
        LibraryOps.set_knowledge(op, [])
        self.assertFalse(copy.knowledge_sources.exists())


class SharingRules(SharedFixture):

    def test_knowledge_must_be_readable_by_the_whole_audience(self):
        op = self.shared(scope=OpScope(Level.ORG))
        pricing = self.source('pricing', level='team', team=self.sales)
        with self.assertRaises(LibraryRefused):
            LibraryOps.set_knowledge(op, [pricing])
        LibraryOps.set_knowledge(op, [self.source('handbook')])  # org-wide: fine

    def test_narrowing_past_a_linked_agent_is_refused(self):
        op = self.shared(scope=OpScope(Level.ORG))
        LibraryOps.link(op, self.lawyer, self.admin)
        with self.assertRaises(LibraryRefused):
            LibraryOps.set_scope(op, OpScope(Level.TEAM, self.sales.pk))
        LibraryOps.set_scope(op, OpScope(Level.ORG, None, Availability.SELECTED,
                                         frozenset({self.legal.pk})))

    def test_deleting_while_linked_is_refused(self):
        op = self.shared()
        LibraryOps.link(op, self.seller, self.admin)
        with self.assertRaises(LibraryRefused):
            LibraryOps.delete(op)

    def test_who_sees_what(self):
        member = User.objects.create_user(email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=member, role=OrgMember.Role.VIEWER)
        TeamMember.objects.create(team=self.legal, user=member)
        sales_op = self.shared('Sales thing')
        org_op = self.shared('Everyone', scope=OpScope(Level.ORG))
        self.assertEqual(set(LibraryOps.visible_to(member, self.org)), {org_op})
        self.assertEqual(set(LibraryOps.visible_to(self.admin, self.org)), {sales_op, org_op})


class Pages(SharedFixture):

    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_the_library_pages_render(self):
        op = self.shared()
        LibraryOps.link(op, self.seller, self.admin)
        for path in ('/library/operations/', f'/library/operations/?library={self.sales.pk}',
                     f'/library/operations/{op.public_id}/'):
            with self.subTest(path=path):
                response = self.client.get(path, headers=HOST)
                self.assertEqual(response.status_code, 200)
        self.assertContains(self.client.get('/library/operations/', {'library': self.sales.pk}, headers=HOST),
                            'Explain a charge')

    def test_create_link_and_the_linked_editor(self):
        response = self.client.post('/library/operations/new/', {'name': 'Triage', 'destination': str(self.sales.pk)},
                                    headers=HOST)
        op = LibraryOperation.objects.get(name='Triage')
        self.assertIn(str(op.public_id), response['Location'])

        offered = self.client.get(f'/agents/{self.seller.public_id}/', headers=HOST)
        self.assertContains(offered, 'Or use one from the library')

        linked = self.client.post(f'/agents/{self.seller.public_id}/operations/link/',
                                  {'operation': str(op.public_id)}, headers=HOST)
        copy = self.seller.operations.get(library_operation=op)
        self.assertIn(str(copy.public_id), linked['Location'])
        editor = self.client.get(f'/agents/ops/{copy.public_id}/', headers=HOST)
        self.assertContains(editor, 'Linked to')
        self.assertContains(editor, 'Detach')

    def test_promote_and_detach_from_the_editor(self):
        operation = OperationService.create(self.seller, self.admin, name='Refunds')
        self.assertContains(self.client.get(f'/agents/ops/{operation.public_id}/', headers=HOST), 'Move to library')
        self.client.post(f'/agents/ops/{operation.public_id}/promote/', {'destination': str(self.sales.pk)},
                         headers=HOST)
        operation.refresh_from_db()
        self.assertIsNotNone(operation.library_operation)
        self.client.post(f'/agents/ops/{operation.public_id}/detach/', headers=HOST)
        operation.refresh_from_db()
        self.assertIsNone(operation.library_operation)

    def test_saving_from_the_page_syncs(self):
        op = self.shared()
        copy = LibraryOps.link(op, self.seller, self.admin)
        self.client.post(f'/library/operations/{op.public_id}/',
                         {'action': 'details', 'name': 'Renamed', 'description': 'd', 'markdown': 'new'},
                         headers=HOST)
        copy.refresh_from_db()
        self.assertEqual(copy.name, 'Renamed')

    def test_a_viewer_cannot_change_it(self):
        member = User.objects.create_user(email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=member, role=OrgMember.Role.VIEWER)
        TeamMember.objects.create(team=self.legal, user=member)
        op = self.shared('Everyone', scope=OpScope(Level.ORG))
        self.client.force_login(member)
        response = self.client.post(f'/library/operations/{op.public_id}/', {'action': 'delete'}, headers=HOST)
        self.assertEqual(response.status_code, 403)
