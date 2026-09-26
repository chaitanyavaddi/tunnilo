from channels.connections.slack.api import SlackApi
from channels.connections.slack.credentials import SlackCredentials
from channels.connections.slack.events import SlackEventReader
from channels.inbound import InboundMessage
from channels.translators import MessageTranslator
from core.conversation import Origin


class SlackMessageTranslator(MessageTranslator):
    """Slack's Events API, read into our thread vocabulary.

    Costs nothing but parsing, and has to: subscribing to `message.channels`
    and friends means Slack sends every message in every channel and DM the
    app is a member of, not only the part addressed to us. Working out who
    sent one is `identify`, and channels.tasks decides the few messages worth
    spending that on.
    """

    def translate(self, payload: dict) -> InboundMessage | None:
        reader = SlackEventReader(payload)
        if not reader.is_understood:
            return None
        return self._message(
            origin=Origin.SLACK,
            channel_id=reader.channel_id,
            thread_key=reader.thread_key,
            message_key=reader.message_key,
            text=reader.text,
            sender_external_id=reader.user_id,
            addressed=reader.addressed,
        )

    def identify(self, message: InboundMessage) -> InboundMessage:
        """One `users.info` call. The email is what places the sender in an
        org here, so it is the one round trip worth making before a ticket."""
        api = SlackApi(SlackCredentials.of(self.row).bot_token)
        return message.with_sender(email=api.email_of(message.sender_external_id))
