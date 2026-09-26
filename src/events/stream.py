"""Following a scope's events as they happen.

The crew runs on a django-q worker. The stream a person is watching is served
by a web process. Two processes, so the in-memory bus cannot reach from one to
the other — and the thing that already spans both is the Event table, which
every publisher writes to anyway (events.recorder).

So this tails it. The browser gets real server-sent events and never polls;
this side asks the database for anything newer than the last row it handed
out. That is also what makes the ordering question answer itself: a reply typed
in Slack and a reply typed in the app both become rows before either is read,
so they come back in the order they actually happened rather than in the order
two sockets happened to deliver them.

Resuming is the same query. SSE gives the browser `Last-Event-ID` on
reconnect, and an Event's own pk is the id — so a dropped connection picks up
exactly where it left off, with nothing missed and nothing repeated.
"""
import time

from django.db import close_old_connections

from events.models import Event

# How long a single stream may hold its worker. Long enough to watch a crew
# think, short enough that an abandoned tab gives the slot back — the browser
# reconnects by itself, and Last-Event-ID means that costs nothing.
MAX_SECONDS = 15 * 60

# How often to look for new rows. Below a person's sense of "immediately",
# above the point where the query cost starts to matter.
INTERVAL = 0.4

# A comment often enough to notice a hung proxy or a client that went away —
# writing to a dead socket is what raises, and that is how the loop ends.
HEARTBEAT_SECONDS = 15


class EventStream:
    """Events for one scope, oldest first, forever until told otherwise."""

    def __init__(self, queryset, *, after_id=0, max_seconds=MAX_SECONDS):
        self._queryset = queryset
        self._after_id = after_id
        self._deadline = time.monotonic() + max_seconds

    @classmethod
    def for_task(cls, task, **kwargs) -> 'EventStream':
        return cls(Event.objects.filter(task=task), **kwargs)

    @classmethod
    def for_chat(cls, chat, **kwargs) -> 'EventStream':
        return cls(Event.objects.filter(chat=chat), **kwargs)

    def backlog(self):
        """Everything already recorded, without waiting. What a page renders
        on first paint, and what sets the id the live stream resumes from."""
        return self._batch()

    def follow(self):
        """Yields (events, is_heartbeat) until the deadline or the client goes.

        A batch rather than one event at a time, because that is how they
        actually arrive: a crew finishing writes its deliberation, its reply
        and its status change within the same moment. A caller that has one
        expensive response to a batch — redrawing a list, re-rendering a pane
        — can then do it once instead of once per event.

        The heartbeat is not an event. It exists so the caller has something
        to write down a socket that may already be closed, which is the only
        way a generator finds out nobody is listening any more.
        """
        last_beat = time.monotonic()
        while time.monotonic() < self._deadline:
            found = self._batch()
            if found:
                last_beat = time.monotonic()
                yield found, False
                continue

            now = time.monotonic()
            if now - last_beat >= HEARTBEAT_SECONDS:
                last_beat = now
                yield [], True
            time.sleep(INTERVAL)

    @property
    def last_id(self) -> int:
        return self._after_id

    def _batch(self):
        # Connections go stale while a stream sits idle — this generator
        # outlives the request that started it, so nothing else will close
        # them for it.
        close_old_connections()
        rows = list(
            self._queryset.filter(pk__gt=self._after_id)
            .select_related('actor', 'agent')
            .order_by('pk')[:200]
        )
        if rows:
            self._after_id = rows[-1].pk
        return rows
