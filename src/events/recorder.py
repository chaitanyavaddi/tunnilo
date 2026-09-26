import logging

from events.envelope import Envelope
from events.models import Event
from events.subscriber import Subscriber

logger = logging.getLogger(__name__)

# Streamed text is not an event — a reply is one message, not four hundred
# rows. Nothing publishes per-delta events today; this keeps it that way if
# something ever tries.
NEVER_RECORDED = frozenset()


class EventRecorder(Subscriber):
    """Writes every published Envelope into the Event table.

    Subscribed to everything, so no publisher has to remember to persist.
    Recording failures are swallowed by the bus — losing an audit row must
    never cost the user the thing they actually asked for.
    """

    def handle(self, envelope: Envelope) -> None:
        if envelope.type in NEVER_RECORDED or not envelope.org_id:
            return
        Event.objects.create(
            org_id=envelope.org_id,
            type=envelope.type,
            summary=envelope.summary[:500],
            actor_id=envelope.actor_id,
            agent_id=envelope.agent_id,
            task_id=envelope.task_id,
            chat_id=envelope.chat_id,
            group_id=envelope.group_id,
            payload=envelope.payload,
            created_at=envelope.occurred_at,
        )
