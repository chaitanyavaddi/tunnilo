import logging
from collections import defaultdict

from events.envelope import Envelope
from events.subscriber import Subscriber

logger = logging.getLogger(__name__)

# Subscribed with no types at all — every event, whatever its namespace.
ANY = '*'


class EventBus:
    """The one place a fact becomes everyone else's business.

    Synchronous, in-process fan-out. A subscriber that raises is logged and
    skipped: publishing is the publisher's own transaction, and a failing
    notification must never roll back the thing that actually happened.

    This is also what keeps entity apps from importing domain apps. `tasks`
    publishes `tasks:task_created`; `chats` subscribes to it. Neither imports
    the other.
    """

    _subscribers: dict = defaultdict(list)

    @classmethod
    def subscribe(cls, subscriber: Subscriber, *types: str) -> Subscriber:
        for event_type in (types or (ANY,)):
            cls._subscribers[str(event_type)].append(subscriber)
        return subscriber

    @classmethod
    def unsubscribe(cls, subscriber: Subscriber) -> None:
        for handlers in cls._subscribers.values():
            while subscriber in handlers:
                handlers.remove(subscriber)

    @classmethod
    def publish(cls, envelope: Envelope) -> Envelope:
        for subscriber in cls._handlers_for(envelope.type):
            try:
                subscriber.handle(envelope)
            except Exception:
                logger.exception('Event subscriber %s failed on %s',
                                 subscriber.name, envelope.type)
        return envelope

    @classmethod
    def publish_all(cls, envelopes) -> None:
        for envelope in envelopes:
            cls.publish(envelope)

    @classmethod
    def reset(cls) -> None:
        cls._subscribers = defaultdict(list)

    @classmethod
    def _handlers_for(cls, event_type: str):
        # Exact subscribers first, then the catch-alls — so the recorder (an
        # ANY subscriber) writes its row after anything that enriches the
        # event has already run.
        return [*cls._subscribers.get(event_type, ()), *cls._subscribers.get(ANY, ())]
