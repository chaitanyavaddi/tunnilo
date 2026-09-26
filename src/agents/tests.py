"""An agent's abilities are exactly its operations, and a group is a roster.

The two halves of the revamp on this side: nothing an agent does is outside an
operation, and nothing a group carries is outside its name, goal and members.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.groups import AgentGroupService
from agents.models import Agent, AgentGroup, Operation
from agents.operations import OperationReferences, OperationService
from knowledge.models import KnowledgeSource
from orgs.models import OrgMember, Organization
from skills.models import Skill
from teams.models import Team, TeamMember
from tools.models import Tool


class AgentFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = get_user_model().objects.create_user(
            email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.ACTIVE)
        self.tool = Tool.objects.create(
            org=self.org, name='Web search', slug='web-search',
            description='Searches the web.', kind=Tool.Kind.CUSTOM)
        self.source = KnowledgeSource.objects.create(
            org=self.org, name='Brand guide', slug='brand-guide', content='Be plain.')


class OperationsAreTheWholeSurface(AgentFixture):

    def test_an_operation_is_born_with_its_instructions(self):
        """An operation with nothing written in it is the thing you came here
        to write, so it opens on a template rather than on a blank page."""
        op = OperationService.create(self.agent, self.user)
        self.assertEqual(op.agent, self.agent)
        self.assertTrue(op.skill.markdown_body.strip())
        self.assertEqual(op.skill.status, Skill.Status.DRAFT)

    def test_an_agent_carries_no_open_ended_skills_or_tools(self):
        """Everything reachable is reachable through an operation. An agent
        with a tool nothing asks it to use is a tool in front of a model that
        has no business reaching for it."""
        for gone in ('skills', 'tools', 'knowledge_sources'):
            self.assertNotIn(gone, {f.name for f in Agent._meta.get_fields()})

    def test_deleting_an_operation_takes_its_instructions(self):
        op = OperationService.create(self.agent, self.user)
        skill_id = op.skill_id
        OperationService.delete(op)
        self.assertFalse(Skill.objects.filter(pk=skill_id).exists())

    def test_renaming_an_operation_moves_its_url(self):
        """An operation's slug is only ever a `?op=` scoped to one agent, so
        freezing it would leave "Listicle" living at ?op=new-operation."""
        op = OperationService.create(self.agent, self.user)
        OperationService.autosave(op, name='Landscape scan')
        self.assertEqual(op.slug, 'landscape-scan')
        self.assertEqual(OperationService.open(self.agent, 'landscape-scan'), op)

    def test_two_operations_never_collide_on_one_agent(self):
        first = OperationService.create(self.agent, self.user)
        second = OperationService.create(self.agent, self.user)
        OperationService.autosave(first, name='Scan')
        OperationService.autosave(second, name='Scan')
        self.assertNotEqual(first.slug, second.slug)

    def test_only_enabled_written_operations_reach_a_prompt(self):
        """An operation nobody has written yet would otherwise teach the agent
        a page of placeholder questions."""
        written = OperationService.create(self.agent, self.user)
        OperationService.autosave(written, name='Scan', markdown='Do the scan.')

        blank = OperationService.create(self.agent, self.user)
        OperationService.autosave(blank, name='Blank', markdown='   ')

        off = OperationService.create(self.agent, self.user)
        OperationService.autosave(off, name='Off', markdown='Never runs.')
        OperationService.set_enabled(off, False)

        self.assertEqual([op.name for op in OperationService.for_prompt(self.agent)], ['Scan'])


class References(AgentFixture):

    def setUp(self):
        super().setUp()
        self.op = OperationService.create(self.agent, self.user)

    def test_naming_a_tool_in_the_instructions_attaches_it(self):
        """Asking somebody to write `{{tool:x}}` and then tick a box to allow
        x is the same question twice, and the second is the one people forget
        — which is an agent told to use a tool it cannot reach."""
        OperationService.autosave(self.op, markdown='Use {{tool:web-search}} first.')
        self.assertEqual([t.slug for t in self.op.tools.all()], ['web-search'])

    def test_knowledge_references_attach_the_same_way(self):
        OperationService.autosave(self.op, markdown='Read {{knowledge:brand-guide}}.')
        self.assertEqual([s.slug for s in self.op.knowledge_sources.all()], ['brand-guide'])

    def test_dropping_a_reference_does_not_detach_what_somebody_chose(self):
        OperationService.autosave(self.op, markdown='Use {{tool:web-search}}.')
        OperationService.autosave(self.op, markdown='No references here.')
        self.assertEqual([t.slug for t in self.op.tools.all()], ['web-search'])

    def test_a_prompt_sees_the_real_name_not_the_token(self):
        rendered = OperationReferences.render(
            self.org, 'Use {{tool:web-search}} and read {{knowledge:brand-guide}}.')
        self.assertEqual(rendered, 'Use `Web search` and read “Brand guide”.')

    def test_a_reference_to_something_deleted_reads_as_words(self):
        """The agent should read a sentence, not a template it cannot fill."""
        self.assertEqual(OperationReferences.render(self.org, 'Use {{tool:long-gone}}.'),
                         'Use long gone.')

    def test_a_reference_from_another_org_resolves_to_nothing(self):
        other = Organization.objects.create(name='Other', subdomain='other')
        Tool.objects.create(org=other, name='Secret', slug='secret', description='')
        OperationService.autosave(self.op, markdown='Use {{tool:secret}}.')
        self.assertEqual(self.op.tools.count(), 0)

    def test_only_what_an_enabled_operation_names_reaches_the_agent(self):
        OperationService.autosave(self.op, name='On', markdown='Use {{tool:web-search}}.')

        other = OperationService.create(self.agent, self.user)
        Tool.objects.create(org=self.org, name='Shell', slug='shell', description='')
        OperationService.autosave(other, name='Off', markdown='Use {{tool:shell}}.')
        OperationService.set_enabled(other, False)

        self.assertEqual({t.slug for t in OperationService.tools_for(self.agent)},
                         {'web-search'})


class GroupsAreRosters(AgentFixture):

    def test_a_group_is_a_name_a_goal_and_its_agents(self):
        """Everything else a group used to carry — a channel, a process, a
        manager, its own skills — belonged to the agents or to the task."""
        fields = {f.name for f in AgentGroup._meta.get_fields()}
        for gone in ('chat', 'process', 'manager_agent', 'skills',
                     'knowledge_sources', 'members', 'visibility', 'folder'):
            self.assertNotIn(gone, fields)
        for kept in ('name', 'goal', 'agents', 'team'):
            self.assertIn(kept, fields)

    def test_toggling_puts_an_agent_on_the_roster_and_takes_it_off(self):
        group = AgentGroupService.create(self.org, self.team, self.user, name='Desk')
        self.assertIs(AgentGroupService.toggle_agent(group, self.agent.pk), True)
        self.assertEqual(AgentGroupService.members(group), [self.agent])
        self.assertIs(AgentGroupService.toggle_agent(group, self.agent.pk), False)
        self.assertEqual(AgentGroupService.members(group), [])

    def test_an_agent_from_another_org_cannot_join(self):
        """A posted id is whatever the form said, not whatever exists."""
        other_org = Organization.objects.create(name='Other', subdomain='other')
        other_team = Team.objects.create(org=other_org, name='T', slug='t')
        outsider = Agent.objects.create(
            org=other_org, team=other_team, name='Nope', slug='nope', role='', goal='')

        group = AgentGroupService.create(self.org, self.team, self.user, name='Desk')
        self.assertIsNone(AgentGroupService.toggle_agent(group, outsider.pk))
        self.assertEqual(AgentGroupService.members(group), [])

    def test_only_published_agents_are_handed_to_the_engine(self):
        """A draft is an agent somebody is still writing; running one is how a
        request gets answered by something half-configured."""
        draft = Agent.objects.create(
            org=self.org, team=self.team, name='Draft', slug='draft', role='', goal='',
            status=Agent.Status.DRAFT)
        group = AgentGroupService.create(self.org, self.team, self.user, name='Desk')
        AgentGroupService.toggle_agent(group, self.agent.pk)
        AgentGroupService.toggle_agent(group, draft.pk)

        self.assertEqual(list(AgentGroupService.spec(group).agents), [self.agent])

    def test_a_platform_roster_stays_out_of_every_list(self):
        AgentGroupService.create(self.org, self.team, self.user, name='Visible')
        AgentGroup.objects.create(org=self.org, team=self.team, name='Internal',
                                  slug='internal', is_internal=True)
        names = [g.name for g in AgentGroupService.visible_to(self.user, self.org)]
        self.assertEqual(names, ['Visible'])

    def test_deleting_a_group_leaves_its_agents_alone(self):
        group = AgentGroupService.create(self.org, self.team, self.user, name='Desk')
        AgentGroupService.toggle_agent(group, self.agent.pk)
        AgentGroupService.delete(group)
        self.assertTrue(Agent.objects.filter(pk=self.agent.pk).exists())
