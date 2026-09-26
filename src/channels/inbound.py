"""What an inbound platform message looks like once it is ours.

This is the seam. Everything above `channels` — the intake, the flow, the
board — deals in this and never in a Slack payload, a ChannelConnection or a
WebClient. Everything platform-shaped, including the round-trip that turns a
Slack user id into an email, happens below it.

A plain frozen value, not a model: it travels on the event bus, so it has to
survive being flattened to a dict and rebuilt on a worker.
"""
from dataclasses import asdict, dataclass, replace


@dataclass(frozen=True)
class InboundMessage:
    org_id: int
    connection_id: int
    platform: str
    # core.conversation.Origin — the vocabulary threads and messages use.
    origin: str

    # Platform-side identifiers. `thread_key` is shared by every message in
    # one thread, which is what makes a ticket per thread possible;
    # `message_key` identifies this turn alone, and is what stops a webhook
    # Slack retried from being recorded twice.
    channel_id: str
    thread_key: str
    message_key: str

    text: str
    sender_email: str = ''
    sender_external_id: str = ''

    # True for a mention or a DM — something addressed to us, and so
    # something that may open a request. A plain reply in a thread is not:
    # it only matters if we already own that thread.
    addressed: bool = False

    def with_sender(self, *, email: str) -> 'InboundMessage':
        """A copy that knows who sent it.

        Separate from construction because finding that out costs a call to
        the platform's own API, and most of what arrives never needs it — see
        channels.tasks for what is worth spending it on.
        """
        return replace(self, sender_email=email)

    def as_payload(self) -> dict:
        return asdict(self)

    @classmethod
    def from_payload(cls, payload: dict) -> 'InboundMessage':
        fields = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in payload.items() if k in fields})

    @property
    def is_usable(self) -> bool:
        return bool(self.text and self.channel_id and self.thread_key)
