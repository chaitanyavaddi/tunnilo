import hashlib
import hmac
import json
import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from channels.connections.slack import SlackChannelConnection, SlackCredentials
from channels.connections.slack.api import SlackApi
from channels.connections.slack.events import SlackEventReader
from channels.connections.slack.mrkdwn import to_mrkdwn
from channels.crypto import decrypt_secret, encrypt_secret
from channels.inbound import InboundMessage
from channels.models import ChannelConnection
from channels.service import ChannelConnectionService, ChannelsService
from channels.tasks import notify_task, receive_callback
from channels.usecases import UseCase
from agents.models import Agent
from core.conversation import Origin
from events.commands import EventBus, EventType, Subscriber
from orgs.models import OrgMember, Organization
from tasks.models import TunnelTask
from teams.models import Team, TeamMember


def _slack_credentials(bot_token='', signing_secret=''):
    """An encrypted credentials blob, as the model stores one."""
    row = ChannelConnection(platform=ChannelConnection.Platform.SLACK)
    row.credentials = SlackCredentials(
        bot_token=bot_token, signing_secret=signing_secret).as_stored()
    return row.credentials_encrypted


class EncryptionRoundTripTests(TestCase):
    def test_encrypt_decrypt_round_trip(self):
        self.assertEqual(decrypt_secret(encrypt_secret('xoxb-abc123')), 'xoxb-abc123')

    def test_blank_in_blank_out(self):
        self.assertEqual(encrypt_secret(''), '')
        self.assertEqual(decrypt_secret(''), '')


class SlackSignatureVerificationTests(TestCase):
    """Security path: a forged or replayed webhook must be rejected."""

    def setUp(self):
        self.secret = 'shh-its-a-secret'
        row = ChannelConnection(platform=ChannelConnection.Platform.SLACK)
        row.credentials = SlackCredentials(
            bot_token='xoxb-x', signing_secret=self.secret).as_stored()
        self.connection = SlackChannelConnection(row)
        self.factory = RequestFactory()

    def _signed_request(self, body: bytes, secret: str, timestamp=None):
        timestamp = timestamp or str(int(time.time()))
        base = f'v0:{timestamp}:'.encode() + body
        signature = 'v0=' + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
        return self.factory.post(
            '/channels/webhook/slack/', data=body, content_type='application/json',
            HTTP_X_SLACK_REQUEST_TIMESTAMP=timestamp, HTTP_X_SLACK_SIGNATURE=signature,
        )

    def test_correctly_signed_request_is_accepted(self):
        request = self._signed_request(b'{"type":"url_verification"}', self.secret)
        self.assertTrue(self.connection.verify(request))

    def test_wrong_secret_is_rejected(self):
        request = self._signed_request(b'{"type":"url_verification"}', 'wrong-secret')
        self.assertFalse(self.connection.verify(request))

    def test_stale_timestamp_is_rejected(self):
        request = self._signed_request(b'{}', self.secret, timestamp=str(int(time.time()) - 3600))
        self.assertFalse(self.connection.verify(request))

    def test_missing_headers_are_rejected(self):
        request = self.factory.post('/channels/webhook/slack/', data=b'{}', content_type='application/json')
        self.assertFalse(self.connection.verify(request))


class SlackEventReadingTests(TestCase):
    """Slack's event vocabulary, read into ours.

    These are the shapes Slack actually sends (docs.slack.dev/reference/events),
    not shapes invented to suit the reader.
    """

    def callback(self, event, team_id='T123ABC456', authorizations=None):
        return {
            'token': 'ZZZ', 'team_id': team_id, 'api_app_id': 'A1',
            'type': 'event_callback', 'event_id': 'Ev1', 'event': event,
            'authorizations': authorizations or [{'team_id': team_id, 'user_id': 'UBOT', 'is_bot': True}],
        }

    def test_the_workspace_id_is_read_from_the_outer_callback(self):
        reader = SlackEventReader(self.callback({'type': 'app_mention'}))
        self.assertEqual(reader.team_id, 'T123ABC456')

    def test_a_mention_is_addressed_and_opens_a_request(self):
        reader = SlackEventReader(self.callback({
            'type': 'app_mention', 'user': 'U123', 'channel': 'C123',
            'text': '<@UBOT> what is the hour of the pearl', 'ts': '1515449522.000016',
        }))

        self.assertTrue(reader.is_understood)
        self.assertTrue(reader.addressed)
        self.assertEqual(reader.text, 'what is the hour of the pearl')
        self.assertEqual(reader.thread_key, '1515449522.000016')

    def test_a_direct_message_is_addressed_whatever_its_event_type(self):
        reader = SlackEventReader(self.callback({
            'type': 'message', 'channel_type': 'im', 'user': 'U123',
            'channel': 'D123', 'text': 'ship it', 'ts': '1.1',
        }))

        self.assertTrue(reader.is_understood)
        self.assertTrue(reader.addressed)

    def test_a_channel_thread_reply_is_understood_but_not_addressed(self):
        """It only matters if we already own the thread — see ChannelIntake."""
        reader = SlackEventReader(self.callback({
            'type': 'message', 'channel_type': 'channel', 'user': 'U123',
            'channel': 'C123', 'text': 'and one more thing',
            'ts': '2.2', 'thread_ts': '1.1',
        }))

        self.assertTrue(reader.is_understood)
        self.assertFalse(reader.addressed)
        self.assertEqual(reader.thread_key, '1.1')
        self.assertEqual(reader.message_key, '2.2')

    def test_an_assistant_thread_reads_its_ids_from_the_nested_object(self):
        reader = SlackEventReader(self.callback({
            'type': 'assistant_thread_started',
            'assistant_thread': {
                'user_id': 'U123', 'channel_id': 'D123', 'thread_ts': '1729999327.187299',
            },
            'event_ts': '1715873754.429808',
        }))

        self.assertTrue(reader.addressed)
        self.assertEqual(reader.channel_id, 'D123')
        self.assertEqual(reader.thread_key, '1729999327.187299')

    def test_our_own_reply_coming_back_is_not_understood(self):
        """Without this the bot answers itself, forever."""
        reader = SlackEventReader(self.callback({
            'type': 'message', 'bot_id': 'B1', 'channel': 'C1',
            'text': 'Got it', 'ts': '3.3',
        }))

        self.assertFalse(reader.is_understood)

    def test_a_message_from_the_apps_own_user_is_not_understood(self):
        reader = SlackEventReader(self.callback({
            'type': 'message', 'user': 'UBOT', 'channel': 'C1',
            'text': 'Got it', 'ts': '3.3',
        }))

        self.assertFalse(reader.is_understood)

    def test_slack_bookkeeping_is_not_somebody_saying_something(self):
        for subtype in ('message_changed', 'channel_join', 'message_deleted'):
            reader = SlackEventReader(self.callback({
                'type': 'message', 'subtype': subtype, 'user': 'U1',
                'channel': 'C1', 'text': 'x', 'ts': '1.1',
            }))
            self.assertFalse(reader.is_understood, subtype)

    def test_an_event_we_do_not_subscribe_to_is_ignored_by_omission(self):
        reader = SlackEventReader(self.callback({'type': 'reaction_added', 'user': 'U1'}))
        self.assertFalse(reader.is_understood)

    def test_slack_markup_is_unwound_into_our_own_text(self):
        reader = SlackEventReader(self.callback({
            'type': 'app_mention', 'user': 'U1', 'channel': 'C1', 'ts': '1.1',
            'text': '<@UBOT> ask <#C9|research> and <@U5> — see <https://x.test|the doc>',
        }))

        self.assertEqual(reader.text, 'ask #research and  — see the doc')


class SlackWorkspaceResolutionTests(TestCase):
    """One callback URL, many workspaces: the org comes from the team id."""

    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.other = Organization.objects.create(name='Beta', subdomain='beta')
        self.connection = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T_ACME', is_active=True)
        ChannelConnection.objects.create(
            org=self.other, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T_BETA', is_active=True)

    def test_a_workspace_resolves_to_the_org_that_connected_it(self):
        found = ChannelConnectionService.for_slack_team('T_ACME')
        self.assertEqual(found.org_id, self.org.pk)

    def test_an_unknown_workspace_resolves_to_nothing(self):
        self.assertIsNone(ChannelConnectionService.for_slack_team('T_NOBODY'))
        self.assertIsNone(ChannelConnectionService.for_slack_team(''))

    def test_a_disconnected_workspace_stops_resolving(self):
        ChannelConnection.objects.filter(pk=self.connection.pk).update(is_active=False)
        self.assertIsNone(ChannelConnectionService.for_slack_team('T_ACME'))


class MrkdwnTests(TestCase):
    """Agents write markdown; Slack speaks mrkdwn."""

    def test_bold_becomes_slacks_single_asterisk(self):
        self.assertEqual(to_mrkdwn('this is **important**'), 'this is *important*')

    def test_italic_becomes_underscores(self):
        self.assertEqual(to_mrkdwn('a *little* thing'), 'a _little_ thing')

    def test_a_heading_becomes_bold_because_slack_has_none(self):
        self.assertEqual(to_mrkdwn('## Results\nfine'), '*Results*\nfine')

    def test_a_link_is_rewritten_into_slacks_own_form(self):
        self.assertEqual(to_mrkdwn('see [the doc](https://x.test)'),
                         'see <https://x.test|the doc>')

    def test_bullets_become_real_bullets(self):
        self.assertEqual(to_mrkdwn('- one\n- two'), '• one\n• two')

    def test_code_is_left_exactly_as_written(self):
        self.assertEqual(to_mrkdwn('run `a ** b` now'), 'run `a ** b` now')
        self.assertEqual(to_mrkdwn('```\n**kwargs\n```'), '```\n**kwargs\n```')

    def test_nothing_in_nothing_out(self):
        self.assertEqual(to_mrkdwn(''), '')

    def test_a_control_character_in_the_text_is_not_read_as_our_own_marker(self):
        """Both markers this converter uses internally stand in for something.
        Text that already contained one was read as bookkeeping: a literal
        NUL was enough to duplicate a code span and swallow the words around
        it."""
        self.assertEqual(to_mrkdwn('before \x000\x00 after `code`'),
                         'before 0 after `code`')
        self.assertEqual(to_mrkdwn('before \x01strong\x01 after **real**'),
                         'before strong after *real*')

    def test_unbalanced_markers_do_not_hang(self):
        """No nested quantifiers, so no catastrophic backtracking — asserted
        rather than assumed, since an agent reply is model output."""
        for text in ('**' + 'a' * 20000, '*' * 5000, '```' + 'x' * 20000):
            to_mrkdwn(text)

    def test_emphasis_inside_emphasis_keeps_both(self):
        self.assertEqual(to_mrkdwn('**bold *and italic* inside**'),
                         '*bold _and italic_ inside*')


@override_settings(MAIN_DOMAIN='testserver', SINGLE_TENANT_SUBDOMAIN=None)
class SlackWebhookTests(TestCase):
    """The callback itself: one URL, no subdomain, no session."""

    def setUp(self):
        self.secret = 'shh-its-a-secret'
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T_ACME', is_active=True,
            credentials_encrypted=_slack_credentials(signing_secret=self.secret))
        self.url = reverse('channel_webhooks:slack')

    def post(self, payload, secret=None, timestamp=None):
        body = json.dumps(payload).encode()
        timestamp = timestamp or str(int(time.time()))
        base = f'v0:{timestamp}:'.encode() + body
        signature = 'v0=' + hmac.new((secret or self.secret).encode(), base, hashlib.sha256).hexdigest()
        return self.client.post(
            self.url, data=body, content_type='application/json',
            HTTP_X_SLACK_REQUEST_TIMESTAMP=timestamp, HTTP_X_SLACK_SIGNATURE=signature)

    def event(self, team_id='T_ACME'):
        return {
            'type': 'event_callback', 'team_id': team_id,
            'event': {'type': 'app_mention', 'user': 'U1', 'channel': 'C1',
                      'text': '<@UBOT> do the thing', 'ts': '1.1'},
            'authorizations': [{'team_id': team_id, 'user_id': 'UBOT', 'is_bot': True}],
        }

    @patch('channels.views.async_task')
    def test_a_signed_event_is_accepted_and_handed_to_a_worker(self, enqueue):
        response = self.post(self.event())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(enqueue.call_args.args[0], 'channels.tasks.receive_callback')

    @patch('channels.views.async_task')
    def test_an_unknown_workspace_is_not_ours_to_answer(self, enqueue):
        response = self.post(self.event(team_id='T_SOMEONE_ELSE'))

        self.assertEqual(response.status_code, 404)
        enqueue.assert_not_called()

    @patch('channels.views.async_task')
    def test_a_forged_signature_is_rejected(self, enqueue):
        response = self.post(self.event(), secret='not-the-secret')

        self.assertEqual(response.status_code, 401)
        enqueue.assert_not_called()

    @patch('channels.views.async_task')
    def test_a_replayed_request_is_rejected(self, enqueue):
        response = self.post(self.event(), timestamp=str(int(time.time()) - 3600))

        self.assertEqual(response.status_code, 401)
        enqueue.assert_not_called()

    def test_the_endpoint_handshake_is_answered_only_to_a_real_signature(self):
        """url_verification carries no team_id, so it is checked against every
        workspace we know rather than skipped."""
        signed = self.post({'type': 'url_verification', 'challenge': 'abc123'})
        self.assertEqual(signed.status_code, 200)
        self.assertEqual(signed.json()['challenge'], 'abc123')

        forged = self.post({'type': 'url_verification', 'challenge': 'abc123'},
                           secret='not-the-secret')
        self.assertEqual(forged.status_code, 401)

    @patch('channels.views.async_task')
    def test_a_body_that_is_not_json_is_a_bad_request(self, enqueue):
        timestamp = str(int(time.time()))
        body = b'not json'
        base = f'v0:{timestamp}:'.encode() + body
        signature = 'v0=' + hmac.new(self.secret.encode(), base, hashlib.sha256).hexdigest()
        response = self.client.post(
            self.url, data=body, content_type='application/json',
            HTTP_X_SLACK_REQUEST_TIMESTAMP=timestamp, HTTP_X_SLACK_SIGNATURE=signature)

        self.assertEqual(response.status_code, 400)
        enqueue.assert_not_called()


class SlackInboundEndToEndTests(TestCase):
    """Callback in, platform-neutral fact out.

    The only thing patched is the Slack API round-trip that turns a user id
    into an email — everything either side of it is the real path.
    """

    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.row = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T_ACME', is_active=True,
            credentials_encrypted=_slack_credentials(bot_token='xoxb-test'))
        self.seen = []
        self.spy = EventBus.subscribe(_Spy(self.seen), EventType.MESSAGE_RECEIVED)

    def tearDown(self):
        EventBus.unsubscribe(self.spy)

    def callback(self, event):
        return {
            'type': 'event_callback', 'team_id': 'T_ACME',
            'event': event,
            'authorizations': [{'team_id': 'T_ACME', 'user_id': 'UBOT', 'is_bot': True}],
        }

    def receive(self, event, email='ana@acme.test'):
        with patch('channels.connections.slack.api.SlackApi.email_of',
                   return_value=email):
            receive_callback(connection_id=self.row.pk, callback=self.callback(event))

    def test_a_mention_becomes_one_inbound_message(self):
        self.receive({'type': 'app_mention', 'user': 'U1', 'channel': 'C1',
                      'text': '<@UBOT> ship the thing', 'ts': '1.1'})

        [envelope] = self.seen
        message = InboundMessage.from_payload(envelope.payload)
        self.assertEqual(message.text, 'ship the thing')
        self.assertEqual(message.sender_email, 'ana@acme.test')
        self.assertEqual(message.origin, Origin.SLACK)
        self.assertTrue(message.addressed)

    def test_our_own_reply_coming_back_produces_nothing(self):
        self.receive({'type': 'message', 'bot_id': 'B1', 'channel': 'C1',
                      'text': 'Got it', 'ts': '1.2'})

        self.assertEqual(self.seen, [])

    def test_an_event_we_do_not_act_on_produces_nothing(self):
        self.receive({'type': 'reaction_added', 'user': 'U1', 'item': {}})

        self.assertEqual(self.seen, [])

    def test_a_mention_with_no_words_in_it_produces_nothing(self):
        """"@tunnel" on its own is not a request."""
        self.receive({'type': 'app_mention', 'user': 'U1', 'channel': 'C1',
                      'text': '<@UBOT>', 'ts': '1.3'})

        self.assertEqual(self.seen, [])

    def test_a_disconnected_workspace_is_not_processed(self):
        ChannelConnection.objects.filter(pk=self.row.pk).update(is_active=False)

        self.receive({'type': 'app_mention', 'user': 'U1', 'channel': 'C1',
                      'text': '<@UBOT> hello', 'ts': '1.4'})

        self.assertEqual(self.seen, [])


class _Spy(Subscriber):
    def __init__(self, sink):
        self.sink = sink

    def handle(self, envelope):
        self.sink.append(envelope)


class FirehoseTests(TestCase):
    """Slack sends every message in every channel the app is in.

    Almost all of it is two colleagues talking, and everything past the drop
    costs something real: identify() spends a call against Slack's rate limit,
    and publishing writes a row the activity feed has to read past.
    """

    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        self.user = get_user_model().objects.create_user(email='ana@acme.test', password='x')
        OrgMember.objects.create(org=self.org, user=self.user)
        self.team = Team.objects.create(org=self.org, name='Platform', slug='platform')
        TeamMember.objects.create(team=self.team, user=self.user)
        self.row = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T_ACME', is_active=True,
            credentials_encrypted=_slack_credentials(bot_token='xoxb-test'))
        self.published = []
        self.spy = EventBus.subscribe(_Spy(self.published), EventType.MESSAGE_RECEIVED)

    def tearDown(self):
        EventBus.unsubscribe(self.spy)

    def deliver(self, event):
        """One callback through the worker, counting what it cost."""
        callback = {
            'type': 'event_callback', 'team_id': 'T_ACME', 'event': event,
            'authorizations': [{'team_id': 'T_ACME', 'user_id': 'UBOT', 'is_bot': True}],
        }
        with patch('channels.connections.slack.api.SlackApi.email_of',
                   return_value='ana@acme.test') as lookup:
            receive_callback(connection_id=self.row.pk, callback=callback)
        return lookup.call_count

    def chatter(self, ts='5.1', thread_ts=None):
        event = {'type': 'message', 'channel_type': 'channel', 'user': 'U_OTHER',
                 'channel': 'C_BUSY', 'text': 'did you see the game', 'ts': ts}
        if thread_ts:
            event['thread_ts'] = thread_ts
        return event

    def mention(self, ts='1.0', channel='C1'):
        return {'type': 'app_mention', 'user': 'U1', 'channel': channel,
                'text': '<@UBOT> ship the thing', 'ts': ts}

    def test_ordinary_chatter_costs_no_slack_call_and_no_event(self):
        calls = self.deliver(self.chatter())

        self.assertEqual(calls, 0, 'spent a users.info call on somebody else’s chat')
        self.assertEqual(self.published, [])

    def test_a_reply_in_a_thread_nobody_owns_is_somebody_elses_conversation(self):
        calls = self.deliver(self.chatter(ts='5.2', thread_ts='5.0'))

        self.assertEqual(calls, 0)
        self.assertEqual(self.published, [])

    def test_a_mention_is_worth_resolving_a_sender_for(self):
        calls = self.deliver(self.mention())

        self.assertEqual(calls, 1)
        self.assertEqual(len(self.published), 1)
        self.assertEqual(self.published[0].payload['sender_email'], 'ana@acme.test')

    def test_a_reply_in_a_thread_we_own_is_kept_without_a_second_lookup(self):
        """The ticket already knows whose it is."""
        self.deliver(self.mention(ts='7.0', channel='C7'))
        task = TunnelTask.objects.create(
            org=self.org, title='t', platform_channel_id='C7',
            source_thread_key='7.0', requester=self.user)
        self.published.clear()

        calls = self.deliver({'type': 'message', 'channel_type': 'channel',
                              'user': 'U1', 'channel': 'C7',
                              'text': 'one more detail', 'ts': '7.3',
                              'thread_ts': '7.0'})

        self.assertEqual(calls, 0, 'looked the sender up again for a thread we own')
        self.assertEqual(len(self.published), 1)
        self.assertEqual(task.source_thread_key, '7.0')

    def test_a_busy_channel_costs_two_indexed_queries_per_message(self):
        """What the drop has to stay cheap enough to do on everything."""
        with self.assertNumQueries(2):     # the connection, then "is it ours"
            self.deliver(self.chatter())


class SlackVoiceTests(TestCase):
    """A Slack thread should read the way the ticket's own chat pane reads —
    agents talking — not like a build bot reporting status."""

    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme')
        row = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T', is_active=True,
            credentials_encrypted=_slack_credentials(bot_token='xoxb-test'))
        self.connection = SlackChannelConnection(row)
        self.task = TunnelTask.objects.create(
            org=self.org, title='What is Orbit?', ref='TUN002',
            platform_channel_id='C1', source_thread_key='1.0')

    def said(self, use_case, **context):
        return self.connection._message_for(use_case, self.task, context)

    def test_nothing_we_say_is_decorated_with_an_emoji(self):
        for use_case in UseCase.values:
            text = self.said(use_case, text='some reason')
            self.assertNotIn(':', text.split('—')[0], use_case)
            self.assertTrue(all(ord(c) < 0x2190 for c in text), f'{use_case}: {text!r}')

    def test_the_only_status_we_announce_is_that_we_have_it(self):
        """It is the one message that is not a duplicate — it lands instantly,
        where the first real reply waits on a crew."""
        self.assertIn('TUN002', self.said(UseCase.TASK_CREATED))

    def test_needing_a_human_is_not_announced_separately(self):
        """It always duplicated the message right behind it — the agent's own
        question, or the blocked reason."""
        self.assertNotIn('TASK_NEEDS_HUMAN', [c.name for c in UseCase])

    def test_a_blocked_reason_is_passed_through_as_the_agent_wrote_it(self):
        text = self.said(UseCase.TASK_BLOCKED,
                         text='I could not work out who should take this.')

        self.assertEqual(text, 'I could not work out who should take this.')


class SlackFailuresAreVisibleTests(TestCase):
    """Slack's error code is the actionable half of a failure, and it used to
    be thrown away — so an agent's reply could simply never arrive with
    nothing anywhere to say why."""

    def setUp(self):
        row = ChannelConnection(
            org=Organization.objects.create(name='A', subdomain='a'),
            platform=ChannelConnection.Platform.SLACK,
            credentials_encrypted=_slack_credentials(bot_token='xoxb-x'))
        row.save()
        self.connection = SlackChannelConnection(row)

    def refusing(self, error):
        from slack_sdk.errors import SlackApiError
        return SlackApiError('boom', response={'ok': False, 'error': error})

    def test_a_refused_message_names_slacks_own_reason(self):
        with patch.object(SlackApi, 'client') as client:
            client.return_value.chat_postMessage.side_effect = self.refusing('not_in_channel')
            with self.assertLogs('channels.connections.slack.api', level='ERROR') as logs:
                self.connection.api().post('C1', '1.0', text='hello')

        self.assertIn('not_in_channel', logs.output[0])

    def test_a_refused_message_still_does_not_raise(self):
        """The turn is already recorded on our side; Slack being unreachable
        must not undo it."""
        with patch.object(SlackApi, 'client') as client:
            client.return_value.chat_postMessage.side_effect = self.refusing('invalid_auth')
            with self.assertLogs('channels.connections.slack.api', level='ERROR'):
                self.connection.api().post('C1', '1.0', text='hello')   # no exception

    def test_a_missing_email_scope_says_so_rather_than_looking_like_a_stranger(self):
        """The symptom — every request declined — points nowhere near the
        cause."""
        with patch.object(SlackApi, 'client') as client:
            client.return_value.users_info.return_value.data = {'user': {'profile': {}}}
            with self.assertLogs('channels.connections.slack.api', level='WARNING') as logs:
                email = self.connection.api().email_of('U1')

        self.assertEqual(email, '')
        self.assertIn('users:read.email', logs.output[0])

    def test_an_identify_failure_names_the_scope_slack_complained_about(self):
        with patch.object(SlackApi, 'client') as client:
            client.return_value.users_info.side_effect = self.refusing('missing_scope')
            with self.assertLogs('channels.connections.slack.api', level='WARNING') as logs:
                self.connection.api().email_of('U1')

        self.assertIn('missing_scope', logs.output[0])


class SilentDeliveryTests(TestCase):
    """Every way an outbound message can go nowhere while the job still
    reports success — which is the shape "why was it not delivered?" takes."""

    def setUp(self):
        self.org = Organization.objects.create(name='A', subdomain='a')
        self.team = Team.objects.create(org=self.org, name='T', slug='t')
        self.row = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T1', is_active=True,
            credentials_encrypted=_slack_credentials(bot_token='xoxb-x'))

    def ticket(self, **kwargs):
        return TunnelTask.objects.create(
            org=self.org, team=self.team, title='t', ref='TUN004', **kwargs)

    def test_a_ticket_with_no_slack_thread_says_it_is_staying_in_the_app(self):
        """A ticket opened from the board has nothing to post to. Ordinary,
        but indistinguishable from a fault unless it says so."""
        task = self.ticket(platform_channel_id='')

        with self.assertLogs('channels.connections.slack', level='INFO') as logs:
            SlackChannelConnection(self.row).notify(
                UseCase.TASK_MESSAGE, task=task, text='hello', agent=None)

        self.assertIn('no Slack thread', logs.output[0])

    def test_an_org_with_no_connection_says_the_message_goes_nowhere(self):
        ChannelConnection.objects.filter(pk=self.row.pk).update(is_active=False)

        with self.assertLogs('channels.service', level='INFO') as logs:
            ChannelsService.notify(self.org, UseCase.TASK_MESSAGE,
                                   task=self.ticket(), text='hello')

        self.assertIn('no active connection', logs.output[0])

    def test_a_vanished_ticket_says_so_rather_than_succeeding_quietly(self):
        with self.assertLogs('channels.tasks', level='WARNING') as logs:
            notify_task(org_id=self.org.pk, use_case=UseCase.TASK_MESSAGE,
                        task_id=999999, text='hello')

        self.assertIn('is gone', logs.output[0])

    def test_a_ticket_that_does_have_a_thread_is_posted_normally(self):
        """The guard must not be so eager that it swallows real deliveries."""
        task = self.ticket(platform_channel_id='C1', source_thread_key='1.0')

        with patch('channels.connections.slack.api.WebClient') as WC:
            ChannelsService.notify(self.org, UseCase.TASK_MESSAGE,
                                   task=task, text='hello', agent=None)

        self.assertTrue(WC.return_value.chat_postMessage.called)


class AgentIdentityFallbackTests(TestCase):
    """An agent's reply has to reach Slack even when Slack will not let it
    wear the agent's face.

    username/icon_url need chat:write.customize, and a token granted before
    that scope was added keeps refusing until the app is reinstalled. That
    refusal used to lose the message — bot chrome arrived, agent replies did
    not, which looked like the integration half-working.
    """

    def setUp(self):
        self.org = Organization.objects.create(name='A', subdomain='a')
        team = Team.objects.create(org=self.org, name='T', slug='t')
        row = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T1', is_active=True,
            credentials_encrypted=_slack_credentials(bot_token='xoxb-x'))
        self.connection = SlackChannelConnection(row)
        self.agent = Agent.objects.create(org=self.org, team=team, name='Orbit Specialist',
                                          slug='orbit', role='r', goal='g')
        self.task = TunnelTask.objects.create(
            org=self.org, team=team, title='t', ref='TUN004',
            platform_channel_id='C1', source_thread_key='1.0')

    def post_with(self, side_effect):
        with patch.object(SlackApi, 'client') as client:
            client.return_value.chat_postMessage.side_effect = side_effect
            with self.assertLogs('channels.connections.slack', level='WARNING'):
                self.connection.notify(UseCase.TASK_MESSAGE, task=self.task,
                                       text='Which orbit do you mean?', agent=self.agent)
            return client.return_value.chat_postMessage.call_args_list

    def refusing_customised(self, error='missing_scope'):
        """Accepts a plain post, refuses one carrying a custom identity."""
        from slack_sdk.errors import SlackApiError

        def attempt(**kwargs):
            if 'username' in kwargs:
                raise SlackApiError('nope', response={'ok': False, 'error': error})
            return type('R', (), {'data': {'ts': '1'}})()
        return attempt

    def test_the_message_still_arrives_without_the_agents_face(self):
        calls = self.post_with(self.refusing_customised())

        self.assertEqual(len(calls), 2, 'did not retry as the bot')
        self.assertIn('username', calls[0].kwargs)
        self.assertNotIn('username', calls[1].kwargs)
        self.assertIn('Which orbit', calls[1].kwargs['text'])

    def test_the_retry_reports_slacks_reason_rather_than_guessing_one(self):
        """It used to assert a missing scope. Slack was saying
        invalid_arguments, and the wrong guess cost a day."""
        with patch.object(SlackApi, 'client') as client:
            client.return_value.chat_postMessage.side_effect = self.refusing_customised(
                'invalid_arguments')
            with self.assertLogs('channels.connections.slack', level='WARNING') as logs:
                self.connection.notify(UseCase.TASK_MESSAGE, task=self.task,
                                       text='hello', agent=self.agent)

        logged = ' '.join(logs.output)
        self.assertIn('invalid_arguments', logged)
        self.assertNotIn('chat:write.customize', logged)

    def test_a_post_slack_accepts_is_never_sent_twice(self):
        with patch.object(SlackApi, 'client') as client:
            client.return_value.chat_postMessage.return_value = type('R', (), {'data': {}})()
            self.connection.notify(UseCase.TASK_MESSAGE, task=self.task,
                                   text='hello', agent=self.agent)

        self.assertEqual(client.return_value.chat_postMessage.call_count, 1)


class TranslatorSeamTests(TestCase):
    """One translator per medium, behind one interface.

    The rest of the platform holds an InboundMessage and never a vendor
    payload, so a second medium is a class beside this one rather than a
    branch inside intake.
    """

    def setUp(self):
        self.org = Organization.objects.create(name='A', subdomain='a')
        self.row = ChannelConnection.objects.create(
            org=self.org, platform=ChannelConnection.Platform.SLACK,
            external_team_id='T1',
            credentials_encrypted=_slack_credentials(bot_token='xoxb-x'))
        self.connection = SlackChannelConnection(self.row)

    def callback(self, event):
        return {'type': 'event_callback', 'team_id': 'T1', 'event': event}

    def test_the_connection_reads_a_payload_through_its_translator(self):
        message = self.connection.inbound(self.callback(
            {'type': 'app_mention', 'user': 'U1', 'channel': 'C1', 'ts': '1.0',
             'text': '<@UBOT> ship the notes'}))

        self.assertEqual(message.text, 'ship the notes')
        self.assertEqual(message.channel_id, 'C1')
        self.assertEqual(message.org_id, self.org.pk)
        self.assertEqual(message.connection_id, self.row.pk)
        self.assertTrue(message.addressed)

    def test_a_payload_we_do_not_act_on_translates_to_nothing(self):
        self.assertIsNone(self.connection.inbound(
            self.callback({'type': 'reaction_added', 'user': 'U1', 'item': {}})))

    def test_resolving_the_sender_is_the_translators_round_trip_not_intakes(self):
        message = self.connection.inbound(self.callback(
            {'type': 'app_mention', 'user': 'U1', 'channel': 'C1', 'ts': '1.0',
             'text': 'hello'}))

        with patch.object(SlackApi, 'client') as client:
            client.return_value.users_info.return_value.data = {
                'user': {'profile': {'email': 'ana@acme.test'}}}
            identified = self.connection.identify(message)

        self.assertEqual(identified.sender_email, 'ana@acme.test')
        self.assertEqual(message.sender_email, '', 'the original is left alone')

    def test_every_registered_platform_answers_the_one_interface(self):
        from channels.connections import PLATFORMS
        from channels.platform import ChannelPlatform

        for platform, cls in PLATFORMS.items():
            self.assertTrue(issubclass(cls, ChannelPlatform), platform)


class CredentialsTests(TestCase):
    """What a medium needs to authenticate is the medium's business, not a
    column each on the shared row."""

    def test_credentials_round_trip_through_the_encrypted_blob(self):
        row = ChannelConnection(platform=ChannelConnection.Platform.SLACK)
        row.credentials = SlackCredentials(
            bot_token='xoxb-abc', signing_secret='shh').as_stored()

        self.assertEqual(SlackCredentials.of(row).bot_token, 'xoxb-abc')
        self.assertEqual(SlackCredentials.of(row).signing_secret, 'shh')

    def test_the_stored_form_is_not_readable_without_the_key(self):
        row = ChannelConnection(platform=ChannelConnection.Platform.SLACK)
        row.credentials = SlackCredentials(bot_token='xoxb-abc').as_stored()

        self.assertNotIn('xoxb-abc', row.credentials_encrypted)

    def test_a_connection_with_nothing_stored_reads_as_empty(self):
        row = ChannelConnection(platform=ChannelConnection.Platform.SLACK)

        self.assertEqual(row.credentials, {})
        self.assertFalse(SlackCredentials.of(row).is_complete)
