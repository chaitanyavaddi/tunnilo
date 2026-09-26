import logging

from slack_sdk.signature import SignatureVerifier

from channels.connections.slack.api import SlackApi
from channels.connections.slack.credentials import SlackCredentials
from channels.connections.slack.mrkdwn import to_mrkdwn
from channels.connections.slack.translator import SlackMessageTranslator
from channels.models import ChannelConnection
from channels.platform import ChannelPlatform
from channels.usecases import UseCase
from core.avatars import agent_avatar_url

logger = logging.getLogger(__name__)


class SlackChannelConnection(ChannelPlatform):
    """One org's Slack workspace. See channels.connections.wrap — every other
    app reaches a connection only through that, never through this class."""

    platform = ChannelConnection.Platform.SLACK

    def __init__(self, row):
        super().__init__(row)
        self.credentials = SlackCredentials.of(row)
        self._translator = SlackMessageTranslator(row)

    @property
    def translator(self) -> SlackMessageTranslator:
        return self._translator

    @staticmethod
    def verify_token(bot_token: str) -> dict | None:
        return SlackApi.identity(bot_token)

    def verify(self, request) -> bool:
        """Slack's own request-signing scheme — see
        docs.slack.dev/authentication/verifying-requests-from-slack."""
        if not self.credentials.signing_secret:
            return False
        verifier = SignatureVerifier(signing_secret=self.credentials.signing_secret)
        return verifier.is_valid_request(body=request.body, headers=request.headers)

    def notify(self, use_case: str, **context):
        task = context.get('task')
        if task is None:
            return
        if not task.platform_channel_id:
            # Nothing to post *to*. A ticket opened from the board or from a
            # group channel in the app has no Slack thread behind it, so this
            # is the ordinary case and not a fault — but it is also exactly
            # what "the message was never delivered" looks like from outside,
            # which is why it says so rather than returning in silence.
            logger.info('%s has no Slack thread, so %s stays in the app.',
                        task.ref or task.pk, use_case)
            return

        if use_case == UseCase.TASK_MESSAGE:
            self._post_agent_reply(task, context.get('text', ''), context.get('agent'))
            return

        text = self._message_for(use_case, task, context)
        if not text:
            return
        self.api().post(task.platform_channel_id, task.source_thread_key,
                         text=text, blocks=self._blocks_for(use_case, task))

    def reply_in_thread(self, channel_id: str, thread_key: str, text: str):
        """Say something back where it was said, with no ticket behind it.

        The one case that needs this is a request we are declining before a
        ticket exists — a sender we cannot place. Every other outbound message
        hangs off a ticket and goes through `notify`.
        """
        if text:
            self.api().post(channel_id, thread_key, text=to_mrkdwn(text))

    def _message_for(self, use_case: str, task, context) -> str:
        """Plain-text fallback — always sent alongside `blocks` (Slack shows
        it in notifications/previews/screen readers, which never render
        blocks) and used alone for any use case with no template below.

        No emoji, and no status chatter. A Slack thread should read the way
        the ticket's own chat pane reads: agents talking. The green ticks and
        raised hands made it read like a build bot, and every one of them
        announced something the next message was about to say properly anyway.
        """
        if use_case == UseCase.TASK_CREATED:
            # The only thing here that is not a duplicate: it lands instantly,
            # where the first real reply waits on a crew.
            return f'Got it — {task.ref}. Working on it.'
        if use_case == UseCase.TASK_BLOCKED:
            # The one message a requester must never be denied: without it a
            # request that cannot proceed is indistinguishable from one still
            # being thought about.
            return to_mrkdwn(context.get('text', '') or 'I could not take this any further.')
        return ''

    def _blocks_for(self, use_case: str, task) -> list | None:
        """Block Kit templates, keyed by use case. Design one at
        https://app.slack.com/block-kit-builder, export its `blocks` array,
        paste it in here and substitute task fields where the design needs
        them. None (every use case, right now — nothing's been designed yet)
        means _message_for's plain text is all that gets sent."""
        return None

    def _post_agent_reply(self, task, text, agent):
        """Posted as the responding Agent's own name/avatar via
        chat:write.customize — that scope has to be added to the Slack app
        (OAuth & Permissions) and the app reinstalled, or Slack silently
        ignores username/icon_url and posts as the bot's default identity.

        icon_url: generated live from the agent's name (core.avatars). In
        Tunnilo's own UI every agent wears the same fixed robot mark, because
        a list of six agents wants six identical marks and one name to read.
        Here it is the opposite: several agents answer in one thread and the
        avatar is the only thing telling their rows apart, so a per-agent face
        earns its place. The generator's /svg output is fine for our <img>
        tags but Slack fetches and re-serves icon_url as a raster image, so
        this asks for /png instead.
        """
        if not text:
            return
        identity = {}
        if agent is not None:
            identity['username'] = agent.name
            # Unstyled: Slack refuses the branded URL with `invalid_arguments`
            # — twelve parameters and raw commas is more than it will take in
            # an icon_url. The face is the same, since it comes from the seed.
            identity['icon_url'] = agent_avatar_url(
                agent.name, fmt='png', styled=False)

        body = to_mrkdwn(text)
        api = self.api()
        channel, thread = task.platform_channel_id, task.source_thread_key
        if api.post(channel, thread, text=body, **identity):
            return
        if not identity:
            return
        # Slack refused it. Losing the agent's face is a cosmetic problem;
        # losing the agent's answer is not, so the message goes again as the
        # bot. The reason was already logged — deliberately not guessed at
        # here, because guessing is how "invalid_arguments" spent a day being
        # read as a missing scope.
        logger.warning('Posting as "%s" failed — sent as the bot instead. '
                       'See the error above for why.', agent.name)
        api.post(channel, thread, text=body)

    def api(self) -> SlackApi:
        return SlackApi(self.credentials.bot_token)

