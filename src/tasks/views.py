from datetime import timedelta

from django.contrib import messages
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views import View

from agents.models import Agent
from chats.services import ChatService
from core.mixins import OrgMemberRequiredMixin
from engine.commands import missing_credential
from events.commands import EventService
from events.stream import EventStream
from tasks.activity import ActivityFeed
from tasks.mixins import TunnelTaskPermissionRequiredMixin
from tasks.models import TunnelTask
from tasks.schedule import WEEKDAY_LABELS, ScheduleKind
from tasks.schemas import TaskCreateSchema, TaskScheduleSchema, TaskStatusUpdateSchema
from tasks.service import TunnelTaskService
from tasks.stream import TaskStream
from teams.service import TeamService
from utils.view_helper import htmx, redirect_to

TEMPLATE_BOARD   = 'pages/tasks/task_board.html'
TEMPLATE_PANEL   = 'partials/tasks/board_with_panel.html'
TEMPLATE_FILTERS = 'partials/tasks/board_filters_response.html'

BOARD_RANGE_DAYS = {'7d': 7, '30d': 30}  # 'all' -> no lower bound

# The task pane's two tabs, chat first. The conversation is what the pane is
# for — it is where the request is actually answered — and the activity feed
# is the audit trail behind it. Whitelisted the same way the agent workspace
# whitelists its own query-string state: an unrecognised value falls back to
# the default instead of 404ing.
PANES = ('chat', 'activity')


def _pick(value, allowed):
    return value if value in allowed else allowed[0]


def _refresh_url(request, task) -> str:
    """Where the pane reloads itself from when the stream says it must.

    The stream's own URL carries the board's view state (which tab, which
    filters) precisely so a redraw can hand it back — without that, every
    status change would silently reset the filters under whoever was watching.
    `after` is the one parameter that belongs to the stream and not the page.
    """
    query = request.GET.copy()
    query.pop('after', None)
    path = reverse('tasks:detail', kwargs={'ref': task.ref})
    return f'{path}?{query.urlencode()}' if query else path


def _task_pane_ctx(request, task):
    """Shared by every view that renders the right-hand pane — same task, same
    shape, wherever it is rendered.

    Only the visible tab's data is queried: Chat and Activity are two
    different reads and the pane never shows both at once. `stream_after` is
    the last event already drawn, which is where the live connection picks up
    — so nothing between the render and the connection can slip through.
    """
    pane   = _pick(request.GET.get('pane'), PANES)
    events = EventService.for_task(task)

    return {
        'task':  task,
        'agents': task.assigned_agents,
        'chat':  task.chat,
        'pane':  pane,
        'activity_rows': ActivityFeed().rows(events) if pane == 'activity' else [],
        'stream_after': events[-1].pk if events else 0,
        'chat_messages': ChatService.messages(task.chat) if pane == 'chat' else [],
        'llm_credential_missing': _missing_credential(task),
        'status_choices': TunnelTask.Status.choices,
        'schedule_kinds': ScheduleKind.choices,
        'weekday_labels': WEEKDAY_LABELS,
    }


def _board_range(request):
    value = request.GET.get('range', '7d')
    return value if value in ('7d', '30d', 'all') else '7d'


def _board_member_ids(request):
    return {int(v) for v in request.GET.get('member', '').split(',') if v.isdigit()}


def _board_agent_ids(request):
    return {int(v) for v in request.GET.get('agent', '').split(',') if v.isdigit()}


def _current_team_members(request):
    """The org's currently-selected team (the same one the sidebar switcher
    shows) and its roster — the filter is scoped to that team's people, not
    every team in the org."""
    team = TeamService.get_current_team(request.org, request.user)
    return team, list(TeamService.get_team_members(team)) if team else []


def _board_ctx(request):
    """The board's columns, filtered. Reused everywhere the columns get
    re-rendered (full page, card click, task create, status change), so a task
    keeps whatever range/member/agent filter was active in the URL through all
    of those instead of only applying on the first load."""
    range_value = _board_range(request)
    date_from = (
        timezone.now() - timedelta(days=BOARD_RANGE_DAYS[range_value])
        if range_value in BOARD_RANGE_DAYS else None
    )
    member_ids = _board_member_ids(request)
    agent_ids = _board_agent_ids(request)
    return {
        'columns': TunnelTaskService.get_board(
            request.org, date_from=date_from,
            member_ids=member_ids or None, agent_ids=agent_ids or None,
        ),
    }


def _board_filter_ctx(request):
    """Filter-bar state — both the full board page and a filter click's own
    htmx response (board_filters_response.html) need all of it, since a click
    there recomputes and OOB-swaps every piece of the bar at once."""
    team, members = _current_team_members(request)
    selected_member_ids = _board_member_ids(request)
    selected_members = [m for m in members if m.user_id in selected_member_ids]
    selected_member = selected_members[0].user if len(selected_members) == 1 else None

    if not selected_member_ids:
        team_filter_label = 'All Members'
    elif selected_member:
        team_filter_label = selected_member.name or selected_member.email
    else:
        team_filter_label = f'{len(selected_members)} members'

    agents = Agent.objects.visible().filter(org=request.org).order_by('name')
    selected_agent_ids = _board_agent_ids(request)
    selected_agents = [a for a in agents if a.pk in selected_agent_ids]
    selected_agent = selected_agents[0] if len(selected_agents) == 1 else None

    if not selected_agent_ids:
        agent_filter_label = 'All Agents'
    elif selected_agent:
        agent_filter_label = selected_agent.name
    else:
        agent_filter_label = f'{len(selected_agents)} agents'

    return {
        'range': _board_range(request),
        'current_team': team,
        'team_members': members,
        'selected_member_ids': selected_member_ids,
        'selected_member': selected_member,
        'team_filter_label': team_filter_label,
        'agents': agents,
        'selected_agent_ids': selected_agent_ids,
        'selected_agent': selected_agent,
        'agent_filter_label': agent_filter_label,
    }


def _missing_credential(task):
    """The first agent on the task whose model has no key configured.

    Any one of them stops the run, so the first is enough to report — and
    naming all of them in a banner would bury the one thing to fix.
    """
    for agent in task.assigned_agents:
        missing = missing_credential(agent.llm_model)
        if missing:
            return missing
    return ''


class TaskBoardView(OrgMemberRequiredMixin, View):
    """A filter click (range pill, or a pick inside the members/agents
    dropdown) hits this same URL+view via htmx — only the response shape
    differs, board+filter-bar pieces instead of the whole page — see
    partials/tasks/board_filters_response.html."""

    def get(self, request):
        ctx = _board_filter_ctx(request)
        ctx.update(_board_ctx(request))
        template = TEMPLATE_FILTERS if htmx(request) else TEMPLATE_BOARD
        return render(request, template, ctx)


class TaskCreateView(OrgMemberRequiredMixin, View):
    """Two callers, two shapes of the same POST: the "Assign to agent" modal
    (full-page form, agent_id set) and the board's floating composer (htmx,
    agent_id always blank).

    Either way the ticket lands in In Queue, on the board, where it can be
    seen and dragged. It does not wait in a holding phase to be understood:
    routing picks it up from there, and the conversation it was born with is
    where anything still missing gets asked."""

    def post(self, request):
        data = TaskCreateSchema.from_post(request)
        hx = htmx(request)

        if not data.is_valid(request.org):
            if hx:
                return render(request, 'partials/tasks/board_columns.html', _board_ctx(request))
            ctx = _board_filter_ctx(request)
            ctx.update(_board_ctx(request))
            ctx['data'] = data
            return render(request, TEMPLATE_BOARD, ctx)

        team = TeamService.get_current_team(request.org, request.user)
        agent = Agent.objects.visible().filter(pk=data.agent_id, org=request.org).first() if data.agent_id else None
        task = TunnelTaskService.create_ticket(request.org, team, request.user,
                                               data.title, data.description, agent)
        messages.success(request, f'"{task.title}" created')

        if hx:
            ctx = _task_pane_ctx(request, task)
            ctx.update(_board_ctx(request))
            ctx['active_ref'] = task.ref
            return render(request, TEMPLATE_PANEL, ctx)
        return redirect_to(request, reverse('tasks:detail', kwargs={'ref': task.ref}))


class TaskDetailView(TunnelTaskPermissionRequiredMixin, View):
    """A direct link to a task is the board with that task already open in the
    right panel, so an htmx card click and a fresh browser tab on the same URL
    land on the same layout. Only the outer chrome differs: htmx gets just the
    board+panel fragment; a full request gets that same content inside the
    whole page.

    The pane's own Chat/Activity tabs come through here too, as `?pane=` —
    which is why the replaced URL carries the whole query string and not just
    the path: `qs_set` in the swapped-in markup reads it back."""
    permission_required = 'tasks.view_task'

    def get(self, request, ref):
        task = self.task
        ctx = _task_pane_ctx(request, task)
        ctx['active_ref'] = task.ref

        if htmx(request):
            ctx.update(_board_ctx(request))
            response = render(request, TEMPLATE_PANEL, ctx)
            query = request.GET.urlencode()
            path = reverse('tasks:detail', kwargs={'ref': task.ref})
            response['HX-Replace-Url'] = f'{path}?{query}' if query else path
            return response

        ctx.update(_board_filter_ctx(request))
        ctx.update(_board_ctx(request))
        return render(request, TEMPLATE_BOARD, ctx)


class TaskStatusUpdateView(TunnelTaskPermissionRequiredMixin, View):
    """Two callers, two responses: dragging a card to another column posts
    this fire-and-forget (htmx, hx-swap="none" — the drag JS already moved the
    DOM node). The right panel's own status select is a real change the user
    is watching, so it targets #task-board and gets the board+panel re-render
    back. Distinguished by HX-Target rather than a second URL: the drag form
    never sets hx-target, the select's form always does."""
    permission_required = 'tasks.manage_task'

    def post(self, request, ref):
        data = TaskStatusUpdateSchema.from_post(request)
        if not data.is_valid():
            return HttpResponse(status=204)
        TunnelTaskService.update_status(self.task, data.status, actor=request.user)

        if 'task-board' in (htmx(request).target or ''):
            ctx = _task_pane_ctx(request, self.task)
            ctx.update(_board_ctx(request))
            ctx['active_ref'] = self.task.ref
            return render(request, TEMPLATE_PANEL, ctx)
        return HttpResponse(status=204)


class TaskScheduleView(TunnelTaskPermissionRequiredMixin, View):
    """The repeat control on the task pane. Answers with the same board+panel
    shape every other pane interaction does, so the header's "Repeat: …" label
    and the board agree without a second round trip."""
    permission_required = 'tasks.manage_task'

    def post(self, request, ref):
        data = TaskScheduleSchema.from_post(request)
        if data.is_valid():
            TunnelTaskService.set_schedule(self.task, data, actor=request.user)
            messages.success(request, self.task.schedule_label)

        ctx = _task_pane_ctx(request, self.task)
        ctx.update(_board_ctx(request))
        ctx['active_ref'] = self.task.ref
        return render(request, TEMPLATE_PANEL, ctx)


class TaskDeleteView(TunnelTaskPermissionRequiredMixin, View):
    permission_required = 'tasks.manage_task'

    def post(self, request, ref):
        TunnelTaskService.delete_task(self.task, actor=request.user)
        messages.success(request, f'{ref} deleted')
        return redirect_to(request, reverse('tasks:board'))


class TaskStreamView(TunnelTaskPermissionRequiredMixin, View):
    """The pane's live connection.

    Held open while a person watches a request happen. The crew that answers
    it runs on a worker and takes minutes; without this the pane would sit
    silent through routing and execution, which is indistinguishable from
    nothing working.

    The permission gate is the mixin, so it runs before a single byte is
    written — a streaming response cannot be un-sent once it has started.
    """
    permission_required = 'tasks.view_task'

    def get(self, request, ref):
        after = request.GET.get('after', '0')
        stream = EventStream.for_task(self.task, after_id=int(after) if after.isdigit() else 0)

        frames = TaskStream(
            self.task,
            pane=_pick(request.GET.get('pane'), PANES),
            refresh_url=_refresh_url(request, self.task),
            message_of=ChatService.message,
        ).frames(stream)
        response = StreamingHttpResponse(frames, content_type='text/event-stream')
        # Nothing about a live stream should be cached or buffered.
        response['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        response['X-Accel-Buffering'] = 'no'   # nginx would otherwise hold it
        return response
