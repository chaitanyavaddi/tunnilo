"""The one place this app talks to Slack's Web API.

https://docs.slack.dev/tools/python-slack-sdk/web

Nothing here raises. A turn is already recorded on our side by the time we
post it, and Slack being unreachable must not undo it — but every failure says
so loudly, because Slack's own error code is the whole answer when it happens:
`not_in_channel` if the bot was never invited, `missing_scope` if the token
predates a scope being granted, `invalid_auth` if it was revoked.
"""
import logging

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

logger = logging.getLogger(__name__)


def reason(exc) -> str:
    """Slack's own error code, which is the actionable half of a failure. The
    exception's str() buries it in a sentence about the HTTP response."""
    response = getattr(exc, 'response', None)
    try:
        return response['error'] or str(exc)
    except (TypeError, KeyError):
        return str(exc)


class SlackApi:
    """A bot token, and the four calls we make with it."""

    def __init__(self, bot_token: str):
        self._token = bot_token

    @staticmethod
    def identity(bot_token: str) -> dict | None:
        """Connect-time check, called before any row exists — confirms the
        token works and returns Slack's own workspace identity (team/team_id)
        to store, instead of trusting whatever the org typed."""
        try:
            return WebClient(token=bot_token).auth_test().data
        except SlackApiError as exc:
            logger.warning('Slack rejected the bot token at connect time: %s', reason(exc))
            return None

    def email_of(self, slack_user_id: str) -> str:
        if not slack_user_id:
            return ''
        try:
            response = self.client().users_info(user=slack_user_id)
        except SlackApiError as exc:
            # Almost always `missing_scope`: users:read.email is what makes
            # Slack return an address at all, and without it every sender
            # looks like a stranger. Worth naming, because the symptom —
            # requests being declined — points nowhere near the cause.
            logger.warning('Slack would not identify %s: %s', slack_user_id, reason(exc))
            return ''
        email = response.data.get('user', {}).get('profile', {}).get('email', '')
        if not email:
            logger.warning(
                'Slack returned no email for %s — the app is probably missing '
                'the users:read.email scope.', slack_user_id)
        return email

    def post(self, channel_id: str, thread_key: str, text: str, blocks=None, **kwargs) -> bool:
        """Whether Slack accepted it — which is what lets a caller send again
        without whatever Slack objected to."""
        if not channel_id:
            return False
        if blocks:
            kwargs['blocks'] = blocks
        try:
            self.client().chat_postMessage(
                channel=channel_id, thread_ts=thread_key, text=text, **kwargs)
        except SlackApiError as exc:
            logger.error('Slack refused a message to %s (thread %s): %s',
                         channel_id, thread_key or '-', reason(exc))
            return False
        return True

    def client(self) -> WebClient:
        """The raw SDK client.

        Public for exactly one caller: `slack_doctor`, which reports what
        Slack itself said — the granted scopes in auth.test's headers, the
        username Slack echoes back on a post. Everything else in the app wants
        the answers above, not the responses.
        """
        return WebClient(token=self._token)

