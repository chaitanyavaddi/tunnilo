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

from chats.models import ChatRun, ChatRunEvent
from core import sse
from core.conversation import MessageKind
from events.catalogue import EventType
from tasks.activity import ActivityFeed

ACTIVITY_ROW  = 'partials/tasks/activity_row.html'
CHAT_MESSAGE  = 'partials/chat/task_chat_message.html'
CHAT_PENDING  = 'partials/chat/task_chat_pending.html'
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
        # Live Exploring shell for the open crew run, when the chat pane is
        # watching — keyed by ChatRun id so the final bubble can replace it.
        self._open_run_id = None
        self._explore_steps = []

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
        # Activity rows only exist on the Activity tab. Emitting them while the
        # Chat tab is open targets a missing #task-activity-rows and wastes
        # bandwidth on a surface that cannot show them.
        if self.pane == 'activity':
            row, is_new = self.feed.absorb(event)
            yield sse.partial(
                render_to_string(ACTIVITY_ROW, {'row': row}),
                target=ACTIVITY_TARGET if is_new else f'#{row.anchor}',
                swap='beforeend' if is_new else 'outerHTML',
            )
            if is_new:
                yield sse.partial('', target='#task-activity-empty', swap='outerHTML')
            return

        if event.type == EventType.CREW_STARTED:
            yield from self._pending(event)
        elif event.type == EventType.MESSAGE_ADDED:
            yield from self._bubble(event)

    def _pending(self, event):
        """Open the same Exploring shell test chat uses while the crew works."""
        run_id = (event.payload or {}).get('run_id')
        if not run_id:
            return
        run = ChatRun.objects.filter(pk=run_id).select_related('agent').first()
        if run is None:
            return
        agent = run.agent or self.task.lead_agent
        if agent is None:
            return
        # Drop any prior pending shell — a structural refresh mid-run can leave
        # a stale one, and two Exploring cards stacked looks broken.
        prev = self._open_run_id
        self._open_run_id = run.pk
        self._explore_steps = []
        if prev and prev != run.pk:
            yield sse.partial('', target=f'#run-{prev}-bubble', swap='delete')
        yield sse.partial(
            render_to_string(CHAT_PENDING, {'agent': agent, 'run': run}),
            target=CHAT_TARGET,
        )

    def _bubble(self, event):
        message = self._message_of(event.payload.get('message_id')) if self._message_of else None
        if message is None:
            return
        # Deliberation is the explore rail, not a second chat bubble.
        if getattr(message, 'kind', None) == MessageKind.THINKING or getattr(message, 'is_thinking', False):
            return

        self._attach_explore(message)
        html = render_to_string(CHAT_MESSAGE, {
            'message': message, 'agent': message.agent or self.task.lead_agent,
            'chat': self.task.chat,
        })

        # Always append to #chat-log. Swapping onto #run-N-bubble fails silently
        # when a structural refresh already removed the pending shell — which is
        # exactly when status flips to in-progress mid-crew, and is why agent
        # replies never appeared in the open chat tab.
        if self._open_run_id is not None:
            yield sse.partial(
                '', target=f'#run-{self._open_run_id}-bubble', swap='delete')
            self._open_run_id = None
            self._explore_steps = []

        yield sse.partial(html, target=CHAT_TARGET)

    def _attach_explore(self, message):
        """Stamp tool_calls onto the message the way ChatService.messages does
        on reload, so the streamed final bubble matches a refresh."""
        run = ChatRun.objects.filter(
            reply_message_id=message.pk,
        ).prefetch_related('events').first()
        if run is None and self._open_run_id:
            run = ChatRun.objects.filter(
                pk=self._open_run_id,
            ).prefetch_related('events').first()
        if run is None:
            message.tool_calls = []
            message.explore_thoughts = 0
            message.explore_tools = 0
            return
        step_kinds = (ChatRunEvent.Kind.TOOL_CALL, ChatRunEvent.Kind.THOUGHT)
        steps = [e for e in run.events.all() if e.kind in step_kinds]
        message.tool_calls = steps
        message.explore_thoughts = sum(
            1 for e in steps if e.kind == ChatRunEvent.Kind.THOUGHT)
        message.explore_tools = sum(
            1 for e in steps if e.kind == ChatRunEvent.Kind.TOOL_CALL)

    def _anchor(self, after_id):
        return render_to_string(STREAM_ANCHOR, {
            'task': self.task, 'stream_after': after_id, 'pane': self.pane,
        })
