"""What every connected medium has to be able to do.

"Channel" here means medium, not Slack channel: Slack today, WhatsApp or
Telegram next, and the rest of the platform must not be able to tell which one
a request came from. One class per medium implements this; nothing above
`channels` ever holds one.

Three responsibilities, deliberately named apart:

  verify()     proves an inbound callback really came from the platform.
  translator   turns a vendor payload into ours, and nothing else.
  notify()     says something back, in whatever form that medium takes.

The translator is a collaborator rather than a method because the two halves
change for different reasons — a new event type to understand is a translator
change; a new message format to post is a connection change — and because
reading a payload must cost nothing. Every message in every channel the app
can see arrives here, and almost none of it is ours.
"""
from abc import ABC, abstractmethod


class ChannelPlatform(ABC):
    """One org's connection to one medium."""

    # channels.models.ChannelConnection.Platform
    platform = ''

    def __init__(self, row):
        self.row = row

    @property
    def org(self):
        return self.row.org

    @property
    @abstractmethod
    def translator(self):
        """This medium's reader — see channels.translators.MessageTranslator."""

    @abstractmethod
    def verify(self, request) -> bool:
        """Whether this callback really came from the platform."""

    @abstractmethod
    def notify(self, use_case: str, **context) -> None:
        """Tell this medium something about a ticket."""

    @abstractmethod
    def reply_in_thread(self, channel_id: str, thread_key: str, text: str) -> None:
        """Say something back where it was said, with no ticket behind it."""

    def inbound(self, callback: dict):
        """A vendor payload as an InboundMessage, or None if it is not ours."""
        return self.translator.translate(callback)

    def identify(self, message):
        """The same message, knowing who sent it — a round trip to the
        platform, so only ever worth making for one about to open a request."""
        return self.translator.identify(message)
