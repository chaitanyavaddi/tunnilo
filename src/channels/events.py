from events.commands import Envelope, EventBus, EventType


class ChannelEvents:
    """Facts about a connected platform.

    `message_received` means "we received an inbound message and understood
    it" — not "bytes arrived". Everything platform-shaped, including the
    lookup that turns a Slack user id into an email, has already happened by
    the time this is published, so a subscriber never has to know Slack
    exists. The payload is a channels.inbound.InboundMessage, flattened.
    """

    @staticmethod
    def message_received(message, *, org):
        return EventBus.publish(Envelope.of(
            EventType.MESSAGE_RECEIVED, org,
            summary=f'Inbound {message.platform} message from {message.sender_email or "an unknown sender"}',
            **message.as_payload(),
        ))
