"""One translator per medium, behind one interface.

A translator's whole job is to turn a vendor payload into
`channels.inbound.InboundMessage` — the seam everything above `channels` deals
in. Where the platform's own API has to be asked something the payload does
not carry (a sender's email, a profile, a channel name), the translator is
what asks: the round trip belongs on this side of the seam, not above it.
"""
from abc import ABC, abstractmethod

from channels.inbound import InboundMessage


class MessageTranslator(ABC):
    """A vendor's vocabulary, read into ours."""

    def __init__(self, row):
        self.row = row

    @abstractmethod
    def translate(self, payload: dict) -> InboundMessage | None:
        """One inbound payload as ours, or None when it is not something we
        act on. Must cost nothing but parsing: this runs on the firehose."""

    def identify(self, message: InboundMessage) -> InboundMessage:
        """The same message with its sender resolved. Costs a call to the
        platform, so callers spend it only where it changes the outcome —
        which is a message about to open a request."""
        return message

    def _message(self, **fields) -> InboundMessage | None:
        """An InboundMessage already carrying this connection's own identity,
        or None when what was read is not usable."""
        message = InboundMessage(
            org_id=self.row.org_id,
            connection_id=self.row.pk,
            platform=self.row.platform,
            **fields,
        )
        return message if message.is_usable else None
