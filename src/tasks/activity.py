"""The event log as something a person reads.

One crew kickoff emits a dozen `engine:*` events — agent started, tool called,
agent finished — and printing all of them turns the Activity tab into a debug
console. A run of them collapses into one line that counts up; a lone one still
reads as itself.

The same object does first paint and the live stream, which is the point: a
row that arrives over SSE and the same row after a reload are produced by one
piece of code, so they cannot disagree about where a group starts or how many
steps it holds.
"""
from dataclasses import dataclass, field


@dataclass
class Row:
    """One line in the feed. `count` is how many events it stands for."""
    event: object
    is_engine: bool
    count: int = 1
    created_at: object = field(default=None)

    def __post_init__(self):
        if self.created_at is None:
            self.created_at = self.event.created_at

    def extend(self, event) -> 'Row':
        self.count += 1
        self.created_at = event.created_at
        return self

    @property
    def anchor(self) -> str:
        """The row's own id in the DOM, stable for the life of the group —
        so an engine group that grows is swapped in place rather than
        appended again."""
        return f'activity-{self.event.pk}'

    @property
    def is_collapsed(self) -> bool:
        return self.is_engine and self.count > 1


class ActivityFeed:
    """Events in, rows out, in order."""

    ENGINE = 'engine'

    def __init__(self):
        self._open = None

    def absorb(self, event):
        """The row this event belongs to, and whether that row is new.

        A consecutive engine event extends the open group and the caller
        re-renders it; anything else starts a row and closes the group.
        """
        is_engine = event.namespace == self.ENGINE
        if is_engine and self._open is not None:
            return self._open.extend(event), False

        row = Row(event=event, is_engine=is_engine)
        self._open = row if is_engine else None
        return row, True

    def rows(self, events) -> list:
        """A whole history, grouped — what the tab renders on first paint."""
        return [row for row, is_new in map(self.absorb, events) if is_new]
