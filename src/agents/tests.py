"""An agent's abilities are exactly its operations, and a group is a roster.

The two halves of the revamp on this side: nothing an agent does is outside an
operation, and nothing a group carries is outside its name, goal and members.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

User = get_user_model()

from agents.models import Agent, Operation
from agents.operations import OperationReferences, OperationService
from knowledge.models import KnowledgeSource
from orgs.models import OrgMember, Organization
from skills.models import Skill
from teams.models import Team, TeamMember
from tools.models import Tool


class AgentFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = User.objects.create_user(
            email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.LIVE)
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

    def test_renaming_an_operation_leaves_its_url_alone(self):
        """The slug is frozen, like every other slug in this codebase.

        It used to follow the name, on the grounds that an operation's slug
        was only ever a `?op=` and nothing linked to it. That stopped being
        true when the operation editor became a page of its own: renaming
        moved the URL out from under the editor you were typing in, so the
        autosave 404'd on blur and the next keystroke was lost.
        """
        op = OperationService.create(self.agent, self.user)
        OperationService.autosave(op, name='Landscape scan')

        self.assertEqual(op.name, 'Landscape scan')
        self.assertEqual(op.slug, 'new-operation')
        self.assertEqual(OperationService.open(self.agent, 'new-operation'), op)

    def test_deleting_an_agent_takes_its_operations_skills_with_it(self):
        """Not only OperationService.delete. An agent delete cascades to its
        operations without touching the service, and the skills used to be
        left behind — which then broke "add operation" on a new agent of the
        same name, on a unique constraint."""
        op = OperationService.create(self.agent, self.user)
        skill_id = op.skill_id
        self.agent.delete()
        self.assertFalse(Skill.objects.filter(pk=skill_id).exists())

    def test_two_operations_never_collide_on_one_agent(self):
        first = OperationService.create(self.agent, self.user)
        second = OperationService.create(self.agent, self.user)
        OperationService.autosave(first, name='Scan')
        OperationService.autosave(second, name='Scan')
        self.assertNotEqual(first.slug, second.slug)

    def test_only_enabled_written_operations_reach_a_prompt(self):
        """An operation nobody has written yet would otherwise teach the agent
        a page of placeholder questions.

        A fresh operation is off by default (item 9 feedback) — one meant to
        reach the prompt in this test turns itself on explicitly, the same
        as a person would from the editor's own switch.
        """
        written = OperationService.create(self.agent, self.user)
        OperationService.autosave(written, name='Scan', markdown='Do the scan.')
        OperationService.set_enabled(written, True)

        blank = OperationService.create(self.agent, self.user)
        OperationService.autosave(blank, name='Blank', markdown='   ')
        OperationService.set_enabled(blank, True)

        off = OperationService.create(self.agent, self.user)
        OperationService.autosave(off, name='Off', markdown='Never runs.')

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
        OperationService.set_enabled(self.op, True)

        other = OperationService.create(self.agent, self.user)
        Tool.objects.create(org=self.org, name='Shell', slug='shell', description='')
        OperationService.autosave(other, name='Off', markdown='Use {{tool:shell}}.')
        OperationService.set_enabled(other, False)

        self.assertEqual({t.slug for t in OperationService.tools_for(self.agent)},
                         {'web-search'})


class ThereAreNoGroups(AgentFixture):
    """DECISIONS section 4 removed agent groups outright — the model, the
    page, the sidebar section, the routing target.

    Tested rather than assumed, because the concept came back twice during
    design: a group coupled agents globally, so editing one silently changed
    every task and routine that used it, and it was a second place to write
    instructions. Collaboration is per task instead.
    """

    def test_the_model_is_gone(self):
        from django.apps import apps
        names = {m.__name__ for m in apps.get_app_config('agents').get_models()}
        self.assertNotIn('AgentGroup', names)
        self.assertNotIn('AgentGroupAgent', names)

    def test_a_task_carries_its_own_agents_and_its_own_notes(self):
        """What replaced a group: the roster lives on the task, so it cannot
        change what any other task does."""
        from tasks.models import TunnelTask
        fields = {f.name for f in TunnelTask._meta.get_fields()}
        self.assertIn('agents', fields)
        self.assertIn('coordination_notes', fields)
        self.assertNotIn('group', fields)


class AgentLifecycle(AgentFixture):

    def test_publish_and_unpublish_are_the_only_two_states(self):
        """DECISIONS section 5: draft to live and back. `inactive` used to sit
        between them, meaning "published but switched off" — a state nothing
        in the product could explain to its owner."""
        self.assertEqual({s for s, _ in Agent.Status.choices},
                         {'draft', 'live', 'archived'})

        agent = Agent.objects.create(
            org=self.org, team=self.team, name='New', slug='new', role='', goal='')
        self.assertTrue(agent.is_draft)

        agent.publish()
        self.assertTrue(agent.is_live)
        agent.unpublish()
        self.assertTrue(agent.is_draft)

    def test_a_draft_is_still_assignable(self):
        """It has to be: the test chat works either side of publishing, and a
        draft that could not be handed work could not be tried out."""
        draft = Agent.objects.create(
            org=self.org, team=self.team, name='Draft', slug='draft', role='', goal='',
            status=Agent.Status.DRAFT)
        self.assertIn(draft, Agent.objects.assignable(org=self.org))

    def test_an_archived_agent_is_not(self):
        gone = Agent.objects.create(
            org=self.org, team=self.team, name='Gone', slug='gone', role='', goal='',
            status=Agent.Status.ARCHIVED)
        self.assertNotIn(gone, Agent.objects.assignable(org=self.org))


class Visibility(AgentFixture):
    """Private / Team / Organization (DECISIONS section 5)."""

    def test_team_visibility_reaches_the_team_and_stops_there(self):
        outsider = User.objects.create_user(email='out@test.com', password='x')

        shared = Agent.objects.create(
            org=self.org, team=self.team, name='Shared', slug='shared', role='', goal='',
            visibility=Agent.Visibility.TEAM)

        self.assertIn(shared, Agent.objects.visible_to(self.user))
        self.assertNotIn(shared, Agent.objects.visible_to(outsider))

    def test_an_agent_on_two_of_my_teams_is_not_listed_twice(self):
        """The team clause is a subquery for exactly this reason — a
        duplicated sidebar row only shows up for the people with the most
        teams."""
        second = Team.objects.create(org=self.org, name='Second', slug='second')
        TeamMember.objects.create(team=second, user=self.user)

        Agent.objects.create(
            org=self.org, team=self.team, name='Shared', slug='shared', role='', goal='',
            visibility=Agent.Visibility.TEAM, owner=self.user)

        slugs = [a.slug for a in Agent.objects.visible_to(self.user)]
        self.assertEqual(len(slugs), len(set(slugs)))




class KeepCurrentLoop(AgentFixture):
    """DECISIONS section 12 — built, and off.

    Tested while the flag is off because that is the state it ships in: the
    models exist and the entry points do not, and a regression here would be
    a feature appearing in the UI before anybody decided it should.
    """

    def setUp(self):
        super().setUp()
        from skills.models import Skill
        skill = Skill.objects.create(org=self.org, name='op', slug='op',
                                     body_html='<p>Original.</p>')
        self.operation = Operation.objects.create(
            org=self.org, agent=self.agent, name='Write a runbook', slug='write',
            skill=skill)

    def test_the_entry_points_stay_hidden_while_the_flag_is_off(self):
        from agents.suggestions import SuggestionService
        self.assertFalse(SuggestionService.enabled())
        SuggestionService.draft(operation=self.operation, proposed_html='<p>Better.</p>')
        self.assertEqual(SuggestionService.pending_for(self.operation), 0)

    @override_settings(FEATURES={'keep_current_loop': True})
    def test_accepting_writes_through_the_same_service_a_person_uses(self):
        """So a suggestion cannot write anything a person could not have
        written themselves."""
        from agents.suggestions import SuggestionService
        suggestion = SuggestionService.draft(
            operation=self.operation, proposed_html='<p>Better.</p>',
            source_label='#content')

        SuggestionService.accept(suggestion, by=self.user)

        self.operation.skill.refresh_from_db()
        self.assertIn('Better.', self.operation.skill.body_html)
        self.assertIn('Better.', self.operation.skill.markdown_body)

    @override_settings(FEATURES={'keep_current_loop': True})
    def test_a_stale_suggestion_is_refused_rather_than_clobbering_an_edit(self):
        """Somebody rewrote the operation after this was drafted. Accepting
        would throw their work away."""
        from agents.operations import OperationService
        from agents.suggestions import SuggestionService

        suggestion = SuggestionService.draft(
            operation=self.operation, proposed_html='<p>Better.</p>')
        OperationService.autosave(self.operation, body_html='<p>Rewritten by hand.</p>')

        self.assertTrue(suggestion.is_stale)
        SuggestionService.accept(suggestion, by=self.user)

        self.operation.skill.refresh_from_db()
        self.assertIn('Rewritten by hand.', self.operation.skill.body_html)
        self.assertTrue(suggestion.is_pending)
