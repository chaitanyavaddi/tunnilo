from dataclasses import dataclass, field, replace
from datetime import datetime

from django.utils import timezone


@dataclass(frozen=True)
class Envelope:
    """One event in flight.

    Carries ids rather than model instances so a subscriber can be handed the
    same value whether it was published inline, replayed from the Event table
    or received from a worker. `summary` is written by the publisher at the
    moment the fact became true — the activity feed shows it verbatim rather
    than re-deriving prose from a payload.
    """

    type: str
    org_id: int
    summary: str = ''
    actor_id: int = None
    agent_id: int = None
    task_id: int = None
    chat_id: int = None
    group_id: int = None
    payload: dict = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=timezone.now)

    @classmethod
    def of(cls, event_type, org, *, summary='', actor=None, agent=None,
           task=None, chat=None, group=None, **payload) -> 'Envelope':
        """Build from model instances (or bare ids, or None) — the form every
        publisher uses, so no caller ever touches `_id` suffixes."""
        return cls(
            type=str(event_type),
            org_id=_pk(org),
            summary=summary,
            actor_id=_pk(actor),
            agent_id=_pk(agent),
            task_id=_pk(task),
            chat_id=_pk(chat),
            group_id=_pk(group),
            payload=payload,
        )

    def about(self, **kwargs) -> 'Envelope':
        """A copy with extra scope attached — how a step enriches an envelope
        it is forwarding (e.g. binding a task to an engine event)."""
        return replace(self, **{f'{k}_id': _pk(v) for k, v in kwargs.items()})

    @property
    def namespace(self) -> str:
        return self.type.split(':', 1)[0] if ':' in self.type else ''


def _pk(value):
    if value is None or isinstance(value, int):
        return value
    return getattr(value, 'pk', None)
