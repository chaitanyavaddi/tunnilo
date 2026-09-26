"""What a ticket's open connection actually sends.

Separated from tasks.views because a stream is not a page: it renders many
small fragments over minutes, each addressed at its own target, and mixing
that in with view functions that render one template and return made both
harder to read.

Everything it emits is a partial the pane already uses. A row that arrives
here and the same row after a reload come from one template, so watching a
request happen and re-opening it later can never show different things.
"""
from django.template.loader import render_to_string

from core import sse
from events.catalogue import EventType
from tasks.activity import ActivityFeed

ACTIVITY_ROW  = 'partials/tasks/activity_row.html'
CHAT_MESSAGE  = 'partials/chat/task_chat_message.html'
STREAM_ANCHOR = 'partials/tasks/task_stream.html'
REFRESH       = 'partials/tasks/task_refresh.html'

ACTIVITY_TARGET = '#task-activity-rows'
CHAT_TARGET     = '#chat-log'

# What a running flow changes that this stream cannot redraw piecemeal: the
# header's status chip, who it is assigned to, and which column the card is
# in. The pane is asked to redraw itself instead, which is both smaller than
# trying and guaranteed to agree with what a reload would show; the redraw
# replaces this stream's own element too, which reconnects it from the event
# that caused it.
STRUCTURAL_EVENTS = frozenset({
    EventType.TASK_STATUS_CHANGED, EventType.TASK_ASSIGNED, EventType.TASK_BLOCKED,
})


class TaskStream:
    """One ticket's events, as SSE frames."""

    def __init__(self, task, *, pane='activity', refresh_url='', message_of=None):
        self.task = task
        self.pane = pane
        self.refresh_url = refresh_url
        self.feed = ActivityFeed()
        # Injected rather than imported: a ticket has no business importing
        # the conversation context to render one of its bubbles.
        self._message_of = message_of

    def frames(self, stream):
        """The whole life of one connection.

        Opens with a comment so the browser sees headers immediately rather
        than after the first thing that happens — which, on a request nobody
        has answered yet, could be a minute away.
        """
        yield sse.comment('open')
        # Rows already on the page still have to go through the feed, or the
        # first live engine event would start a new group instead of joining
        # the one the page is showing.
        self.feed.rows(stream.backlog())

        for events, is_heartbeat in stream.follow():
            if is_heartbeat:
                yield sse.comment('alive')
                continue
            for event in events:
                yield from self._render(event)
            # Once for the batch, not once per event. A crew finishing writes
            # its reply and its status change together, and asking the pane to
            # redraw twice would make it flicker for nothing.
            if self.refresh_url and any(e.type in STRUCTURAL_EVENTS for e in events):
                yield sse.partial(
                    render_to_string(REFRESH, {'refresh_url': self.refresh_url,
                                               'seq': events[-1].pk}),
                    target='#task-refresh', swap='outerHTML',
                )

        yield sse.partial(self._anchor(stream.last_id), target='#task-stream', swap='outerHTML')

    def _render(self, event):
        row, is_new = self.feed.absorb(event)
        yield sse.partial(
            render_to_string(ACTIVITY_ROW, {'row': row}),
            target=ACTIVITY_TARGET if is_new else f'#{row.anchor}',
            swap='beforeend' if is_new else 'outerHTML',
        )
        if is_new:
            # The tab's "nothing has happened yet" line, now untrue.
            yield sse.partial('', target='#task-activity-empty', swap='outerHTML')

        if event.type == EventType.MESSAGE_ADDED and self.pane == 'chat':
            yield from self._bubble(event)

    def _bubble(self, event):
        message = self._message_of(event.payload.get('message_id')) if self._message_of else None
        if message is None:
            return
        yield sse.partial(
            render_to_string(CHAT_MESSAGE, {
                'message': message, 'agent': self.task.lead_agent,
                'chat': self.task.chat,
            }),
            target=CHAT_TARGET,
        )

    def _anchor(self, after_id):
        return render_to_string(STREAM_ANCHOR, {
            'task': self.task, 'stream_after': after_id, 'pane': self.pane,
        })
