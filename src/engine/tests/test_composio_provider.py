"""Composio session wiring — open (search) vs pinned (direct) paths."""
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from engine.crewai_tools.composio_provider import (
    OPEN_TOOLKIT, _create_session, _drop_slugs, _invalid_slugs_from_error,
)


class CreateSessionTests(SimpleTestCase):
    def test_open_toolkit_uses_search_session_not_direct_tools(self):
        session = MagicMock()
        session.tools.return_value = [
            MagicMock(name='COMPOSIO_SEARCH_TOOLS'),
            MagicMock(name='COMPOSIO_MULTI_EXECUTE_TOOL'),
        ]
        client = MagicMock()
        client.sessions.create.return_value = session

        tools = _create_session(
            client,
            'user-2',
            {'slack': OPEN_TOOLKIT},
            {'slack': ['ca_123']},
            agent_slug='bot',
        )

        kwargs = client.sessions.create.call_args.kwargs
        self.assertEqual(kwargs['toolkits'], {'enable': ['slack']})
        self.assertNotIn('session_preset', kwargs)
        self.assertNotIn('tools', kwargs)
        self.assertFalse(kwargs['manage_connections'])
        session.update.assert_not_called()
        self.assertEqual(len(tools), 2)

    @patch('composio.SESSION_PRESET_DIRECT_TOOLS', 'direct_tools', create=True)
    def test_re_enables_search_after_direct_tools_preset(self):
        session = MagicMock()
        session.tools.return_value = [
            MagicMock(name='SLACK_SEND_MESSAGE'),
            MagicMock(name='COMPOSIO_SEARCH_TOOLS'),
        ]
        client = MagicMock()
        client.sessions.create.return_value = session

        tools = _create_session(
            client,
            'org-acme',
            {'slack': ['SLACK_SEND_MESSAGE']},
            {'slack': ['ca_123']},
            agent_slug='bot',
        )

        kwargs = client.sessions.create.call_args.kwargs
        self.assertEqual(kwargs['session_preset'], 'direct_tools')
        self.assertFalse(kwargs['manage_connections'])
        self.assertEqual(
            kwargs['tools'],
            {'slack': {'enable': ['SLACK_SEND_MESSAGE']}},
        )
        session.update.assert_called_once_with(search={'enable': True})
        self.assertEqual(len(tools), 2)

    @patch('composio.SESSION_PRESET_DIRECT_TOOLS', 'direct_tools', create=True)
    def test_search_update_failure_still_returns_tools(self):
        session = MagicMock()
        session.tools.return_value = [MagicMock(name='SLACK_SEND_MESSAGE')]
        session.update.side_effect = RuntimeError('search unavailable')
        client = MagicMock()
        client.sessions.create.return_value = session

        tools = _create_session(
            client,
            'org-acme',
            {'slack': ['SLACK_SEND_MESSAGE']},
            {'slack': ['ca_123']},
            agent_slug='bot',
        )
        self.assertEqual(len(tools), 1)

    @patch('composio.SESSION_PRESET_DIRECT_TOOLS', 'direct_tools', create=True)
    def test_retries_without_stale_slugs_composio_rejects(self):
        """One renamed Composio slug must not wipe the whole toolkit."""
        session = MagicMock()
        session.tools.return_value = [MagicMock(name='SLACK_LIST_ALL_USERS')]
        client = MagicMock()
        client.sessions.create.side_effect = [
            RuntimeError(
                '400 Invalid tool slugs in config.tools: '
                'SLACK_LIST_ALL_SLACK_TEAM_USERS_WITH_PAGINATION, '
                'SLACK_LIST_ALL_USERS_IN_A_USER_GROUP. '
                'Please provide valid tool slugs.'
            ),
            session,
        ]

        tools = _create_session(
            client,
            'user-2',
            {'slack': [
                'SLACK_LIST_ALL_USERS',
                'SLACK_LIST_ALL_SLACK_TEAM_USERS_WITH_PAGINATION',
                'SLACK_LIST_ALL_USERS_IN_A_USER_GROUP',
            ]},
            {'slack': ['ca_123']},
            agent_slug='bot',
        )

        self.assertEqual(len(tools), 1)
        self.assertEqual(client.sessions.create.call_count, 2)
        retry_tools = client.sessions.create.call_args_list[1].kwargs['tools']
        self.assertEqual(
            retry_tools,
            {'slack': {'enable': ['SLACK_LIST_ALL_USERS']}},
        )

    def test_open_session_retries_per_toolkit_on_account_mismatch(self):
        """Stale Slack ca_ must not wipe a good Gmail connection."""
        gmail_session = MagicMock()
        gmail_session.tools.return_value = [
            MagicMock(name='COMPOSIO_SEARCH_TOOLS'),
            MagicMock(name='COMPOSIO_MULTI_EXECUTE_TOOL'),
        ]
        client = MagicMock()
        client.sessions.create.side_effect = [
            RuntimeError(
                '400 Could not find connected account(s) ca_OLD '
                'belonging to user "user-1".'
            ),
            RuntimeError(
                '400 Could not find connected account(s) ca_OLD '
                'belonging to user "user-1".'
            ),
            gmail_session,
        ]

        tools = _create_session(
            client,
            'user-1',
            {'slack': OPEN_TOOLKIT, 'gmail': OPEN_TOOLKIT},
            {'slack': ['ca_OLD'], 'gmail': ['ca_NEW']},
            agent_slug='bot',
        )

        self.assertEqual(client.sessions.create.call_count, 3)
        # First call batched both; then slack alone fails; gmail alone works.
        self.assertEqual(
            client.sessions.create.call_args_list[0].kwargs['toolkits'],
            {'enable': ['slack', 'gmail']},
        )
        self.assertEqual(len(tools), 2)

    def test_invalid_slug_parser_and_drop(self):
        bad = _invalid_slugs_from_error(RuntimeError(
            'Invalid tool slugs in config.tools: FOO, BAR. Please provide '
            'valid tool slugs.'
        ))
        self.assertEqual(bad, {'FOO', 'BAR'})
        allowed = {'slack': ['FOO', 'KEEP'], 'gmail': ['BAR']}
        self.assertTrue(_drop_slugs(allowed, bad))
        self.assertEqual(allowed, {'slack': ['KEEP']})
