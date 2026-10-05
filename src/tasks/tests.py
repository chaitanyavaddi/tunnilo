"""A ticket owns its conversation, and there is no planning phase.

Both of those are the point of the revamp, so both are asserted here rather
than left to be noticed when something downstream breaks.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from channels.inbound import InboundMessage
from chats.models import Chat, ChatMessage
from core.conversation import MessageRole, Origin
from orgs.models import OrgMember, Organization
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService
from teams.models import Team, TeamMember


# django-q enqueues the flow on every ticket the moment it is created. Left
# alone the broker would try to run a crew inside the test, so nothing is
# enqueued at all: what these assert is the ticket and its conversation, not
# what a worker does with them afterwards.
@override_settings(Q_CLUSTER={**settings.Q_CLUSTER, 'sync': True})
class TaskFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = get_user_model().objects.create_user(
            email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)

    def open_ticket(self, title='Do the thing', description='Please do it'):
        return TunnelTaskService.create_ticket(
            self.org, self.team, self.user, title, description)


class TicketOwnsItsConversation(TaskFixture):

    def test_a_ticket_is_born_with_a_chat(self):
        """Before routing, not after. A requester who says more while the
        ticket is still being placed has to have somewhere for it to land."""
        task = self.open_ticket()
        self.assertIsNotNone(task.chat)
        self.assertEqual(task.chat.kind, Chat.Kind.TASK)
        self.assertEqual(task.chat.task, task)

    def test_the_opening_message_is_the_ask_itself(self):
        task = self.open_ticket(description='Please do it')
        opening = task.chat.messages.get()
        self.assertEqual(opening.role, MessageRole.USER)
        self.assertEqual(opening.content, 'Please do it')
        self.assertEqual(opening.user, self.user)

    def test_a_ticket_with_no_description_opens_on_its_title(self):
        task = self.open_ticket(title='Fix the build', description='')
        self.assertEqual(task.chat.messages.get().content, 'Fix the build')

    def test_deleting_a_ticket_takes_its_conversation(self):
        task = self.open_ticket()
        chat_id = task.chat_id
        TunnelTaskService.delete_task(task)
        self.assertFalse(Chat.objects.filter(pk=chat_id).exists())
        self.assertFalse(ChatMessage.objects.filter(chat_id=chat_id).exists())


class NoPlanningPhase(TaskFixture):

    def test_a_new_ticket_is_in_the_queue_and_on_the_board(self):
        """There is no waiting room any more. A request that has just arrived
        is visible and draggable, not held back until a crew agrees it is
        understood."""
        task = self.open_ticket()
        self.assertEqual(task.status, TunnelTask.Status.IN_QUEUE)

        board = dict((status, items) for status, _, items in
                     TunnelTaskService.get_board(self.org))
        self.assertIn(task, board[TunnelTask.Status.IN_QUEUE])

    def test_a_task_has_no_phase_at_all(self):
        self.assertFalse(hasattr(TunnelTask, 'Phase'))
        self.assertNotIn('phase', {f.name for f in TunnelTask._meta.get_fields()})

    def test_every_status_column_is_on_the_board(self):
        columns = [status for status, _, _ in TunnelTaskService.get_board(self.org)]
        self.assertEqual(columns, [s for s, _ in TunnelTask.Status.choices])


class Assignment(TaskFixture):

    def setUp(self):
        super().setUp()
        from agents.models import Agent
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.LIVE)
        self.second = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Editor', slug='editor',
            role='Editor', goal='Check things', status=Agent.Status.LIVE)

    def test_one_agent_names_it_on_the_conversation(self):
        """ChatRunner is handed a chat and has to know who it is running as,
        so the assignment lives on the row rather than being read back through
        the task every turn."""
        task = self.open_ticket()
        TunnelTaskService.route_to_agent(task, self.agent)

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.agent])
        self.assertEqual(task.chat.agent, self.agent)
        self.assertEqual(task.assignee_label, 'Scout')

    def test_several_agents_leave_the_conversation_unattributed(self):
        """Every reply names its own speaker — the only honest way to show
        several agents answering in one transcript."""
        task = self.open_ticket()
        TunnelTaskService.assign(task, [self.agent, self.second],
                                 notes='Scout drafts, Editor checks it.')

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.agent, self.second])
        self.assertIsNone(task.chat.agent)
        self.assertEqual(task.assignee_label, 'Scout, Editor')
        self.assertEqual(task.coordination_notes, 'Scout drafts, Editor checks it.')

    def test_assigning_replaces_rather_than_adds(self):
        task = self.open_ticket()
        TunnelTaskService.assign(task, [self.agent, self.second])
        TunnelTaskService.assign(task, [self.second])

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.second])

    def test_order_survives_a_round_trip(self):
        """A coordination note like "draft it, then have legal check it" only
        means something against a stable list."""
        task = self.open_ticket()
        TunnelTaskService.assign(task, [self.second, self.agent])

        task.refresh_from_db()
        self.assertEqual(task.assigned_agents, [self.second, self.agent])

    def test_an_unrouted_task_says_it_is_still_routing(self):
        task = self.open_ticket()
        self.assertFalse(task.is_routed)
        self.assertEqual(task.assignee_label, 'Routing…')


class ChannelIntake(TaskFixture):

    def message(self, text='Can you look at this?', thread='1700.1', msg='1700.1'):
        return InboundMessage(
            org_id=self.org.pk, connection_id=None, platform='slack',
            origin=Origin.SLACK, channel_id='C1', thread_key=thread,
            message_key=msg, text=text, sender_email='sam@acme.test', addressed=True)

    def test_a_first_mention_opens_a_ticket_with_the_ask_in_it(self):
        task, created = TunnelTaskService.get_or_create_from_mention(self.org, self.message())
        self.assertTrue(created)
        self.assertEqual(task.chat.messages.get().content, 'Can you look at this?')
        self.assertEqual(task.chat.messages.get().origin, Origin.SLACK)

    def test_a_second_mention_in_the_same_thread_reuses_the_ticket(self):
        first, _ = TunnelTaskService.get_or_create_from_mention(self.org, self.message())
        again, created = TunnelTaskService.get_or_create_from_mention(
            self.org, self.message(text='Still there?', msg='1700.2'))
        self.assertFalse(created)
        self.assertEqual(again.pk, first.pk)

    def test_a_retried_webhook_does_not_say_the_same_thing_twice(self):
        """Slack retries a webhook it thinks we missed; `external_ref` is what
        stops the retry becoming a second sentence in the transcript."""
        from chats.services import ChatService

        task, _ = TunnelTaskService.get_or_create_from_mention(self.org, self.message())
        ChatService.add_user_message(task.chat, 'Can you look at this?',
                                     user=self.user, external_ref='1700.1')
        self.assertEqual(task.chat.messages.count(), 1)

    def test_a_different_thread_opens_a_second_ticket(self):
        TunnelTaskService.get_or_create_from_mention(self.org, self.message())
        _, created = TunnelTaskService.get_or_create_from_mention(
            self.org, self.message(thread='1800.1', msg='1800.1'))
        self.assertTrue(created)
        self.assertEqual(TunnelTask.objects.count(), 2)


class Approvals(TaskFixture):
    """DECISIONS section 9: a pause where an agent needs a NAMED person to
    approve an action before it continues."""

    def setUp(self):
        super().setUp()
        from agents.models import Agent
        from tasks.approvals import ApprovalService
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.LIVE)
        self.task = self.open_ticket()
        self.approval = ApprovalService.ask(
            org=self.org, chat=self.task.chat, agent=self.agent, of=self.user,
            summary='wants to post the weekly digest to #content', task=self.task)

    def test_a_decision_is_recorded_once(self):
        """Two people clicking Approve a second apart must not produce two
        different records of who allowed it."""
        from django.contrib.auth import get_user_model
        from tasks.approvals import ApprovalService

        other = get_user_model().objects.create_user(email='other@test.com', password='x')
        ApprovalService.decide(self.approval, approved=True, by=self.user)
        ApprovalService.decide(self.approval, approved=False, by=other)

        self.approval.refresh_from_db()
        self.assertEqual(self.approval.status, 'approved')
        self.assertEqual(self.approval.decided_by, self.user)

    def test_only_the_named_person_can_decide(self):
        """Otherwise the name on the request is decorative, which is the whole
        point of asking somebody rather than anybody."""
        from django.contrib.auth import get_user_model
        from orgs.models import OrgMember

        other = get_user_model().objects.create_user(email='nosy@test.com', password='x')
        OrgMember.objects.create(org=self.org, user=other, role=OrgMember.Role.EDITOR)
        self.client.force_login(other)

        response = self.client.post(
            f'/tasks/approvals/{self.approval.pk}/decide/', {'decision': 'approve'},
            headers={'host': f'{self.org.subdomain}.lvh.me:8000'})

        self.assertEqual(response.status_code, 404)
        self.approval.refresh_from_db()
        self.assertTrue(self.approval.is_pending)


class ArtifactStorage(TaskFixture):
    """Where an artifact's bytes go, and how the next step reaches them."""

    def test_with_r2_configured_the_file_is_private_and_linked_by_signature(self):
        from unittest import mock
        from tasks.artifacts import ArtifactStore

        task = self.open_ticket()
        with mock.patch('tasks.artifacts.r2') as r2:
            r2.configured.return_value = True
            r2.presigned_url.return_value = 'https://signed.example/x?sig=1'
            artifact = ArtifactStore.put_task_outcome(task, 'findings')

            r2.put.assert_called_once()
            self.assertEqual(artifact.url, '')
            self.assertEqual(ArtifactStore.link(artifact), 'https://signed.example/x?sig=1')

            ArtifactStore.delete(artifact)
            r2.delete.assert_called_once_with(artifact.storage_key)

    def test_without_r2_the_file_goes_to_bunny_and_keeps_its_cdn_url(self):
        from unittest import mock
        from tasks.artifacts import ArtifactStore

        task = self.open_ticket()
        with mock.patch('tasks.artifacts.r2') as r2, \
                mock.patch.object(ArtifactStore, '_upload', return_value='https://cdn.example/a.md'):
            r2.configured.return_value = False
            artifact = ArtifactStore.put_task_outcome(task, 'findings')

        self.assertEqual(ArtifactStore.link(artifact), 'https://cdn.example/a.md')
