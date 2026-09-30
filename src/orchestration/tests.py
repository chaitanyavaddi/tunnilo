"""The journey, without a planning phase in it.

A request is routed, then worked. It is never held in a waiting room while a
crew interrogates the person who asked about work the agent already knows how
to do — which is the whole of what this removes, so it is what these assert.
"""
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from agents.models import Agent
from core.conversation import MessageKind
from flows.commands import CrewOutcome
from orchestration.execution import ClosureRequest, ExecuteStep
from orchestration.routing import RoutingStep
from orchestration.service import DEFAULT_STEPS, TaskFlowRunner
from orgs.models import OrgMember, Organization
from provisioning.defaults import PlatformDefaults
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService
from teams.models import Team, TeamMember


@override_settings(Q_CLUSTER={**settings.Q_CLUSTER, 'sync': True})
class FlowFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = get_user_model().objects.create_user(
            email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)

        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.LIVE,
            visibility=Agent.Visibility.ORGANIZATION)
        PlatformDefaults.platform_agents(self.org)

    def ticket(self, text='Look into the outage'):
        return TunnelTaskService.create_ticket(self.org, self.team, self.user, text, text)


class TheJourneyHasNoPlanningStep(FlowFixture):

    def test_the_default_steps_are_route_brief_introduce_close_work(self):
        self.assertEqual([s.name for s in DEFAULT_STEPS],
                         ['routing', 'briefing', 'introduction', 'closure', 'execution'])

    def test_work_starts_as_soon_as_a_ticket_has_an_owner(self):
        """No gate in front of it. An agent that genuinely cannot start asks
        in its reply, which is a conversation; interrogating the requester
        first was a process."""
        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        TunnelTaskService.set_brief(task, 'Do the research.')
        self.assertTrue(ExecuteStep().applies_to(_context(task)))

    def test_a_finished_ticket_is_never_worked_again(self):
        """Doing the work over the top of a closed request and landing back on
        need-human is a closed request quietly reopening itself."""
        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        TunnelTaskService.set_brief(task, 'Do the research.')
        TunnelTaskService.close(task)
        self.assertFalse(ExecuteStep().applies_to(_context(task)))
        self.assertFalse(TaskFlowRunner.should_advance(task))

    def test_need_human_waits_unless_the_requester_said_something_new(self):
        """Delivery parks the ticket on need-human. A duplicate advance must
        not re-kick the crew and invent a reply to a message nobody sent."""
        from chats.services import ChatService

        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        TunnelTaskService.set_brief(task, 'Do the research.')
        TunnelTaskService.update_status(task, TunnelTask.Status.NEED_HUMAN)
        ChatService.add_assistant_message(
            task.chat, 'Here is what I found.', agent=self.agent, task=task)

        self.assertFalse(ExecuteStep().applies_to(_context(task)))

        ChatService.add_user_message(
            task.chat, 'Thanks — one more thing?', user=self.user, task=task)
        self.assertTrue(ExecuteStep().applies_to(_context(task)))


class Routing(FlowFixture):

    def test_a_named_agent_wins_without_a_kickoff(self):
        """A routing decision the requester already made costs nothing to
        honour, and is what they actually want."""
        task = self.ticket('@scout can you look at this')
        with patch('orchestration.crews.routing.TaskRoutingCrew.kickoff') as kickoff:
            result = RoutingStep().run(_context(task))

        kickoff.assert_not_called()
        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.agent])
        self.assertTrue(task.brief)
        self.assertTrue(result.advanced)

    def test_routing_writes_into_the_conversation_the_ticket_already_had(self):
        """It opens nothing. A requester who said more while this was deciding
        does not lose what they said."""
        task = self.ticket('@scout please look')
        chat_id = task.chat_id
        RoutingStep().run(_context(task))

        task.refresh_from_db()
        self.assertEqual(task.chat_id, chat_id)
        self.assertEqual(task.chat.messages.first().content, '@scout please look')
        self.assertTrue(task.chat.messages.filter(role='assistant').exists())
        self.assertIn('What they asked', task.brief)

    def test_routing_stores_the_managers_brief_for_specialists(self):
        task = self.ticket('draft the launch note')
        reply = (
            '{"target": "agents", "ids": [%d], '
            '"brief": "**What they asked**\\nDraft the launch note.\\n\\n'
            '**Plan**\\n1. Scout — draft it.", '
            '"reasoning": "Scout handles drafting."}' % self.agent.pk
        )
        with patch('orchestration.crews.routing.TaskRoutingCrew.kickoff',
                   return_value=_outcome(reply)):
            RoutingStep().run(_context(task))

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.agent])
        self.assertIn('Draft the launch note', task.brief)
        self.assertIn('Scout handles drafting', task.chat.messages.filter(
            role='assistant').last().content)

    def test_a_ticket_that_already_has_an_owner_is_left_alone(self):
        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        self.assertFalse(RoutingStep().applies_to(_context(task)))

    def test_a_question_about_the_place_is_marked_rather_than_placed(self):
        """It has to persist on the ticket: a follow-up reply days later
        re-enters the flow from scratch and must reach the same conclusion.
        This used to be recorded by routing to a hidden group."""
        from tasks.models import TunnelTask
        task = self.ticket('what can you actually do here?')

        with patch('orchestration.crews.routing.TaskRoutingCrew.kickoff',
                   return_value=_outcome('{"target": "introduction", "reasoning": "Asking about us."}')):
            RoutingStep().run(_context(task))

        task.refresh_from_db()
        self.assertEqual(task.kind, TunnelTask.Kind.INTRODUCTION)
        self.assertFalse(task.is_routed)

    def test_several_agents_and_their_coordination_notes(self):
        """DECISIONS section 4: what replaced groups. The notes are written
        into this task and no other."""
        second = Agent.objects.create(
            org=self.org, team=self.team, name='Editor', slug='editor',
            role='Editor', goal='Check things', status=Agent.Status.LIVE)
        task = self.ticket('draft and check the announcement')

        reply = ('{"target": "agents", "ids": [%d, %d], '
                 '"notes": "Scout drafts, Editor checks.", '
                 '"reasoning": "Two of them, in that order."}' % (self.agent.pk, second.pk))
        with patch('orchestration.crews.routing.TaskRoutingCrew.kickoff',
                   return_value=_outcome(reply)):
            RoutingStep().run(_context(task))

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.agent, second])
        self.assertEqual(task.coordination_notes, 'Scout drafts, Editor checks.')

    def test_an_id_that_was_never_on_the_roster_is_declined(self):
        """A model asked to pick from a roster will occasionally return an id
        that was never on it. Resolving that against anything wider would hand
        the work to another team's agent."""
        task = self.ticket()
        with patch('orchestration.crews.routing.TaskRoutingCrew.kickoff',
                   return_value=_outcome('{"target": "agents", "ids": [999999], "reasoning": "x"}')):
            result = RoutingStep().run(_context(task))

        task.refresh_from_db()
        self.assertFalse(task.is_routed)
        self.assertTrue(result.blocked)


class Execution(FlowFixture):

    def test_the_answer_is_posted_and_handed_back_to_the_requester(self):
        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        TunnelTaskService.set_brief(task, 'Look into it.')

        with patch('orchestration.crews.execution.TaskExecutionCrew.kickoff',
                   return_value=CrewOutcome(reply='Here is what I found.')):
            result = ExecuteStep().run(_context(task))

        self.assertTrue(result.advanced)
        task.refresh_from_db()
        self.assertEqual(task.status, TunnelTask.Status.NEED_HUMAN)
        self.assertEqual(task.chat.messages.last().content, 'Here is what I found.')

    def test_an_agent_that_closed_the_ticket_mid_run_keeps_it_closed(self):
        """The crew can close with its own tool while this instance is still
        holding the row it loaded before that happened."""
        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        TunnelTaskService.set_brief(task, 'Look into it.')

        def close_then_answer(*_args, **_kwargs):
            TunnelTaskService.close(TunnelTask.objects.get(pk=task.pk))
            return CrewOutcome(reply='Done — closing it.')

        with patch('orchestration.crews.execution.TaskExecutionCrew.kickoff',
                   side_effect=close_then_answer):
            ExecuteStep().run(_context(task))

        task.refresh_from_db()
        self.assertEqual(task.status, TunnelTask.Status.SUCCESS)

    def test_nobody_assigned_blocks_rather_than_answering_anyway(self):
        """A chair on its own is not a crew — it would answer in place of
        whoever should have been assigned, and hide that nobody was."""
        task = self.ticket()
        result = ExecuteStep().run(_context(task))
        self.assertTrue(result.is_blocked)


class Closure(FlowFixture):

    def test_an_explicit_instruction_is_honoured_by_the_platform(self):
        """The polite version does not work: an agent holding the closing tool
        was asked to close a ticket, said it had, and never called it."""
        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        _say(task, 'close the task please')

        TaskFlowRunner.advance(task)
        task.refresh_from_db()
        self.assertEqual(task.status, TunnelTask.Status.SUCCESS)

    def test_an_instruction_about_closing_later_is_not_one_to_close_now(self):
        for said in ("don't close it yet", 'close it once the tests pass'):
            with self.subTest(said=said):
                task = self.ticket()
                _say(task, said)
                self.assertFalse(ClosureRequest.asked_in(task.chat))

    def test_deliberation_never_counts_as_the_requester_speaking(self):
        task = self.ticket()
        _say(task, 'close the task', kind=MessageKind.THINKING)
        self.assertFalse(ClosureRequest.asked_in(task.chat))


def _outcome(reply):
    """A crew reply, without running one."""
    return CrewOutcome(reply=reply)


def _context(task):
    from flows.commands import FlowContext
    return FlowContext(task=task, actor=task.requester, chat=task.chat,
                       agents=task.assigned_agents)


def _say(task, text, kind=MessageKind.MESSAGE):
    from chats.models import ChatMessage
    from core.conversation import MessageRole
    return ChatMessage.objects.create(
        chat=task.chat, role=MessageRole.USER, kind=kind,
        content=text, user=task.requester)


class TheWorkerPath(FlowFixture):
    """`orchestration.tasks.advance_task` is what django-q actually calls.

    Tested because nothing else reached it: every other test constructs a
    FlowContext by hand and calls a step directly, so a stale query in the
    loader ran only on a worker — where the failure is a line in a log nobody
    is tailing, not a red test. It shipped exactly that way: the loader still
    asked for select_related('agent', 'group') after those fields were
    replaced, so every task sat In Queue forever and the agent never answered.
    """

    def test_a_task_with_an_agent_is_loaded_and_advanced(self):
        from orchestration.tasks import advance_task

        task = self.ticket()
        TunnelTaskService.route_to_agent(task, self.agent)
        TunnelTaskService.set_brief(task, 'Handle it.')

        with patch('orchestration.crews.execution.TaskExecutionCrew.kickoff',
                   return_value=_outcome('Here is what happened.')) as kickoff:
            advance_task(task.pk)

        self.assertTrue(kickoff.called, 'the worker never reached the execution crew')
        task.refresh_from_db()
        self.assertTrue(
            task.chat.messages.filter(role='assistant').exists(),
            'the agent did not answer in the task it was assigned to')

    def test_an_unrouted_task_reaches_routing_from_the_worker(self):
        from orchestration.tasks import advance_task

        task = self.ticket()
        with patch('orchestration.crews.routing.TaskRoutingCrew.kickoff',
                   return_value=_outcome(
                       '{"target": "agents", "ids": [%d], "brief": "Do it.", '
                       '"reasoning": "Theirs."}' % self.agent.pk)), \
             patch('orchestration.crews.execution.TaskExecutionCrew.kickoff',
                   return_value=_outcome('Done.')):
            advance_task(task.pk)

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.agent])
        self.assertEqual(task.brief, 'Do it.')
