"""A conversation belongs to a task or to an agent's bench, and nothing else.

There are no threads and no channels any more, so what these hold is the
shape that replaced them: one transcript per chat, one run per turn, and a
send that streams its reply over the request that started it.
"""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.models import Agent
from chats.models import Chat, ChatMessage, ChatRun, ChatRunEvent
from chats.services import ChatRunner, ChatService, SendChatMessage
from core.conversation import MessageKind, MessageRole
from engine.commands import Frame, FrameKind
from engine.frames import ToolCall
from orgs.models import OrgMember, Organization
from teams.models import Team, TeamMember


class ChatFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = get_user_model().objects.create_user(
            email='sam@acme.test', password='x', name='Sam')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Ops', slug='ops')
        TeamMember.objects.create(team=self.team, user=self.user)
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, owner=self.user, name='Scout', slug='scout',
            role='Researcher', goal='Find things', status=Agent.Status.LIVE)
        self.chat = ChatService.for_agent(self.org, self.agent, self.user)


class OneTranscriptPerChat(ChatFixture):

    def test_there_is_no_thread_between_a_chat_and_its_messages(self):
        """A channel was a conversation about nothing in particular, which is
        what made it need threads. A task already is the subject."""
        self.assertNotIn('thread', {f.name for f in ChatMessage._meta.get_fields()})
        self.assertNotIn('threads', {f.name for f in Chat._meta.get_fields()})

    def test_the_first_turn_names_the_conversation(self):
        ChatService.add_user_message(self.chat, 'What can you find about X?', user=self.user)
        self.chat.refresh_from_db()
        self.assertEqual(self.chat.title, 'What can you find about X?')

    def test_history_leaves_out_errors_thinking_and_other_voices(self):
        """Replayed as a plain assistant turn, another agent's message reads
        as something *it* said — and continues a conversation with a colleague
        it thinks is itself."""
        other = Agent.objects.create(org=self.org, team=self.team, name='Chief',
                                     slug='chief', role='', goal='')
        ChatService.add_user_message(self.chat, 'hello', user=self.user)
        ChatService.add_assistant_message(self.chat, 'mine', agent=self.agent)
        ChatService.add_assistant_message(self.chat, 'broke', agent=self.agent, is_error=True)
        ChatService.add_assistant_message(self.chat, 'inner', agent=self.agent,
                                          kind=MessageKind.THINKING)
        ChatService.add_assistant_message(self.chat, 'theirs', agent=other)

        self.assertEqual([t.content for t in ChatService.history(self.chat)],
                         ['hello', 'mine'])

    def test_a_platform_reply_names_its_own_speaker(self):
        other = Agent.objects.create(org=self.org, team=self.team, name='Chief',
                                     slug='chief', role='', goal='')
        message = ChatService.add_assistant_message(self.chat, 'routed', agent=other)
        self.assertEqual(message.speaker, 'Chief')


class OneRunPerTurn(ChatFixture):

    def frames(self, *frames):
        return patch('chats.services.runner.converse', return_value=iter(frames))

    def test_a_turn_records_the_ask_the_run_and_the_reply(self):
        with self.frames(Frame(kind=FrameKind.DONE, text='Found it.')):
            list(ChatRunner.stream(SendChatMessage(self.chat, 'Find X', self.user)))

        self.assertEqual([m.content for m in self.chat.messages.all()], ['Find X', 'Found it.'])
        run = ChatRun.objects.get()
        self.assertEqual(run.status, ChatRun.Status.SUCCEEDED)
        self.assertEqual(run.chat, self.chat)
        self.assertEqual(run.reply_message.content, 'Found it.')

    def test_a_failure_is_still_a_turn_in_the_transcript(self):
        """The user can see what went wrong inline, rather than watching the
        conversation stop for no stated reason."""
        with self.frames(Frame(kind=FrameKind.ERROR, text='No credential.')):
            list(ChatRunner.stream(SendChatMessage(self.chat, 'Find X', self.user)))

        reply = self.chat.messages.last()
        self.assertTrue(reply.is_error)
        self.assertEqual(ChatRun.objects.get().status, ChatRun.Status.FAILED)

    def test_walking_away_mid_stream_never_leaves_a_run_running(self):
        """Without this every abandoned stream left a row the Logs tab shows
        as forever-running."""
        stream = ChatRunner.stream(SendChatMessage(self.chat, 'Find X', self.user))
        next(stream)          # the opening frame, so the run exists
        stream.close()        # the tab went away

        self.assertEqual(ChatRun.objects.get().status, ChatRun.Status.CANCELLED)

    def test_a_conversation_with_nobody_assigned_records_the_ask_and_stops(self):
        """A task's chat before routing has no agent — the flow picks the
        message up off the event instead."""
        unassigned = ChatService.for_task(self.org, title='New', created_by=self.user)
        with self.frames(Frame(kind=FrameKind.DONE, text='nope')):
            list(ChatRunner.stream(SendChatMessage(unassigned, 'Hello?', self.user)))

        self.assertEqual([m.content for m in unassigned.messages.all()], ['Hello?'])
        self.assertFalse(ChatRun.objects.exists())

    def test_thought_frames_persist_and_reload_on_the_reply(self):
        """Plan / thinking from the event bus stay on the step rail after the
        stream ends and after a page reload."""
        with self.frames(
            Frame(kind=FrameKind.THOUGHT, label='Plan', text='Ask for email.'),
            Frame(kind=FrameKind.THOUGHT, label='Thinking', text='Need ',
                  meta={'stream': 'start'}),
            Frame(kind=FrameKind.THOUGHT, label='Thinking', text='address.',
                  meta={'stream': 'append'}),
            Frame(kind=FrameKind.TOOL,
                  tool=ToolCall(name='SLACK_FIND', arguments='{}')),
            Frame(kind=FrameKind.THOUGHT, label='SLACK_FIND', text='[]',
                  meta={'tool_result': True}),
            Frame(kind=FrameKind.DONE, text='What is your email?'),
        ):
            list(ChatRunner.stream(SendChatMessage(self.chat, 'ping me', self.user)))

        run = ChatRun.objects.get()
        kinds = list(run.events.order_by('seq').values_list('kind', 'label', 'text'))
        self.assertEqual(kinds, [
            (ChatRunEvent.Kind.THOUGHT, 'Plan', 'Ask for email.'),
            (ChatRunEvent.Kind.THOUGHT, 'Thinking', 'Need address.'),
            (ChatRunEvent.Kind.TOOL_CALL, 'SLACK_FIND', '{}\n\n→ []'),
        ])

        reply = self.chat.messages.filter(role=MessageRole.ASSISTANT).get()
        steps = ChatService.messages(self.chat)[-1].tool_calls
        self.assertEqual(reply.content, 'What is your email?')
        self.assertEqual(
            [(s.kind, s.label, s.text) for s in steps],
            kinds,
        )


class Sending(ChatFixture):

    def test_a_send_streams_its_reply_over_the_same_request(self):
        self.client.force_login(self.user)
        with patch('chats.services.runner.converse',
                   return_value=iter([Frame(kind=FrameKind.DONE, text='Found it.')])):
            response = self.client.post(
                f'/chats/{self.chat.pk}/send/', {'message': 'Find X'},
                headers={'host': 'acme.lvh.me:8000'})
            body = b''.join(response.streaming_content).decode()

        self.assertEqual(response['Content-Type'], 'text/event-stream')
        self.assertIn('Found it.', body)
        self.assertEqual(self.chat.messages.filter(role=MessageRole.ASSISTANT).count(), 1)

    def test_somebody_else_cannot_send_into_your_conversation(self):
        stranger = get_user_model().objects.create_user(email='no@one.test', password='x')
        OrgMember.objects.create(org=self.org, user=stranger, role=OrgMember.Role.VIEWER)
        self.client.force_login(stranger)

        response = self.client.post(f'/chats/{self.chat.pk}/send/', {'message': 'hi'},
                                    headers={'host': 'acme.lvh.me:8000'})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.chat.messages.exists())

    def test_a_send_streams_thought_steps_into_the_rail(self):
        self.client.force_login(self.user)
        with patch('chats.services.runner.converse', return_value=iter([
            Frame(kind=FrameKind.THOUGHT, label='Plan', text='Ask first.'),
            Frame(kind=FrameKind.DONE, text='Email?'),
        ])):
            response = self.client.post(
                f'/chats/{self.chat.pk}/send/', {'message': 'hi'},
                headers={'host': 'acme.lvh.me:8000'})
            body = b''.join(response.streaming_content).decode()

        self.assertIn('Ask first.', body)
        self.assertIn('chat-tool-step', body)
        self.assertIn('Exploring', body)
        self.assertIn('1 thought', body)
        self.assertIn('Explored', body)
        self.assertIn('Email?', body)

    def test_tool_result_thought_merges_into_the_open_tool_step(self):
        """Regression: a NameError here used to kill the SSE mid-turn and
        leave the pending bubble spinning forever."""
        self.client.force_login(self.user)
        with patch('chats.services.runner.converse', return_value=iter([
            Frame(kind=FrameKind.TOOL,
                  tool=ToolCall(name='slack_list_all_users', arguments='{}')),
            Frame(kind=FrameKind.THOUGHT, label='slack_list_all_users',
                  text='{"ok": true}', meta={'tool_result': True}),
            Frame(kind=FrameKind.DONE, text='Here are the users.'),
        ])):
            response = self.client.post(
                f'/chats/{self.chat.pk}/send/', {'message': 'list users'},
                headers={'host': 'acme.lvh.me:8000'})
            body = b''.join(response.streaming_content).decode()

        self.assertIn('data-tool-name="slack_list_all_users"', body)
        # Quoted CSS inside hx-target="..." used to truncate the attribute and
        # abort the stream with querySelectorAll SyntaxError.
        self.assertIn('hx-target="#run-', body)
        self.assertIn('[data-tool-name=slack_list_all_users]', body)
        self.assertNotIn('[data-tool-name=&quot;', body)
        self.assertIn('{&quot;ok&quot;: true}', body)
        self.assertIn('Here are the users.', body)
        self.assertNotIn('The reply stream failed', body)
