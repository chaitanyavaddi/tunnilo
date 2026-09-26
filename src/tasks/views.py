"""The Tasks list and its pane.

Five fixed-height status sections that scroll independently (DECISIONS
section 7), and a 420px pane for whichever task is selected. Selection is
`?task=REF`, so a task somebody is looking at is a URL they can send.

The board (kanban) view is a secondary view with no detail pane and is built
after the list.
"""
from datetime import timedelta

from django.http import Http404, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views import View

from agents.models import Agent
from chats.services import ChatService
from core.mixins import OrgMemberRequiredMixin
from engine.commands import missing_credential
from events.commands import EventService
from tasks.activity import ActivityFeed
from tasks.approvals import ApprovalRequest, ApprovalService
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService
from tasks.stream import TaskStream
from teams.service import TeamService

TEMPLATE_LIST = 'pages/tasks/list.html'

RANGE_DAYS = {'7': 7, '30': 30}   # 'all' -> no lower bound

# The pane's two tabs, chat first: the conversation is what the pane is for,
# and the activity feed is the audit trail behind it. Whitelisted so an
# unrecognised value falls back to the default rather than 404ing.
PANES = ('chat', 'activity')

# What an empty section says. One sentence each, in that section's own terms
# — five identical "Nothing here" lines tell a reader nothing about which
# five things are empty (DECISIONS section 11: an empty state invites).
EMPTY_COPY = {
    TunnelTask.Status.IN_QUEUE:    'Nothing waiting to be picked up.',
    TunnelTask.Status.IN_PROGRESS: 'No tasks in progress.',
    TunnelTask.Status.NEED_HUMAN:  'No tasks waiting on a person.',
    TunnelTask.Status.SUCCESS:     'Nothing finished in this period.',
    TunnelTask.Status.FAILED:      'Nothing has failed. Good.',
}


def _pick(value, allowed):
    return value if value in allowed else allowed[0]


def _period(request):
    value = request.GET.get('period', '7')
    return value if value in ('7', '30', 'all') else '7'


def _ids(request, key):
    return {int(v) for v in request.GET.get(key, '').split(',') if v.isdigit()}


def _missing_credential(task):
    """The first agent on the task whose model has no key configured.

    Any one of them stops the run, so the first is enough to report — naming
    all of them in a banner would bury the one thing to fix.
    """
    for agent in task.assigned_agents:
        missing = missing_credential(agent.llm_model)
        if missing:
            return missing
    return ''


class TaskBoardView(OrgMemberRequiredMixin, View):

    def get(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        period = _period(request)
        date_from = (timezone.now() - timedelta(days=RANGE_DAYS[period])
                     if period in RANGE_DAYS else None)

        raw = TunnelTaskService.get_board(
            request.org, team=team, date_from=date_from,
            member_ids=_ids(request, 'member') or None,
            agent_ids=_ids(request, 'agent') or None,
        )
        sections = [(status, label, items, EMPTY_COPY.get(status, 'Nothing here.'))
                    for status, label, items in raw]
        total = sum(len(items) for _, _, items in raw)
        task = _selected(request, raw)

        return render(request, TEMPLATE_LIST, {
            'title': 'Tasks',
            'active': 'tasks',
            'team': team,
            'team_label': team.name if team else 'No team',
            'sections': sections,
            'total': total,
            'period': period,
            'task': task,
            'team_agents': Agent.objects.assignable(org=request.org, team=team).order_by('name'),
            **(_pane_ctx(request, task) if task else {}),
        })


def _selected(request, sections):
    """Whichever task `?task=` names, or the first one there is.

    Falling back rather than showing an empty pane: the pane is most of the
    screen, and a list with nothing selected wastes it.
    """
    ref = request.GET.get('task', '')
    everything = [t for _, _, items in sections for t in items]
    if ref:
        found = next((t for t in everything if t.ref == ref), None)
        if found is not None:
            return found
    return everything[0] if everything else None


def _pane_ctx(request, task):
    """Only the visible tab's data is read: Chat and Activity are two
    different queries and the pane never shows both at once."""
    pane = _pick(request.GET.get('pane'), PANES)
    events = EventService.for_task(task)
    return {
        'pane': pane,
        # The ivory "task manager suggestion" (DECISIONS section 7).
        #
        # Precisely when routing tried and could not place it: the flow only
        # moves a ticket to need-human when a step reported it was blocked
        # (see TaskFlowRunner._report). A brand-new task has no agents either,
        # and telling somebody "none of your agents can do this" before
        # anything has looked would be a lie.
        'show_suggestion': (not task.is_routed
                            and task.status == TunnelTask.Status.NEED_HUMAN),
        'messages': ChatService.messages(task.chat) if pane == 'chat' and task.chat else [],
        'activity_rows': ActivityFeed().rows(events) if pane == 'activity' else [],
        'stream_after': events[-1].pk if events else 0,
        'llm_credential_missing': _missing_credential(task),
        'approvals': list(task.approvals.select_related(
            'requested_by_agent', 'decided_by').order_by('created_at')),
    }


class TaskCreateView(OrgMemberRequiredMixin, View):
    """New task, from the modal.

    Agents the requester picked are final — RoutingStep only fires when
    nobody was assigned, because re-deciding for somebody is the platform
    overruling the user.
    """

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        title = (request.POST.get('title') or '').strip()
        if not title:
            return redirect('tasks:board')

        agents = []
        if request.POST.get('mode') == 'choose':
            picked = {int(v) for v in request.POST.getlist('agents') if v.isdigit()}
            agents = list(Agent.objects.assignable(org=request.org, team=team)
                          .filter(pk__in=picked))

        # Coordination notes only mean something with more than one agent, and
        # the box is hidden until then — so a stray value from a stale form is
        # dropped rather than stored where nothing will ever read it.
        notes = (request.POST.get('coordination_notes') or '').strip() if len(agents) > 1 else ''

        task = TunnelTaskService.create_ticket(
            request.org, team, request.user, title,
            (request.POST.get('description') or '').strip(),
            agents=agents, notes=notes)
        return redirect(f"{request.path.rstrip('new/')}?task={task.ref}")


class TaskDetailView(OrgMemberRequiredMixin, View):
    """A bare /tasks/<ref>/ is the list with that task selected — the pane is
    not a page of its own."""

    def get(self, request, ref):
        return redirect(f"/tasks/?task={ref}")


class TaskStatusUpdateView(OrgMemberRequiredMixin, View):

    def post(self, request, ref):
        task = _task(request, ref)
        status = request.POST.get('status', '')
        if status in dict(TunnelTask.Status.choices):
            TunnelTaskService.update_status(task, status, actor=request.user)
        return redirect(f"/tasks/?task={task.ref}")


class TaskDeleteView(OrgMemberRequiredMixin, View):

    def post(self, request, ref):
        _task(request, ref).delete()
        return redirect('tasks:board')


class ApprovalDecideView(OrgMemberRequiredMixin, View):
    """Approve or decline, from the ivory card in the transcript.

    Scoped to the person it was asked of, not merely to the org. An approval
    names who has to decide it (DECISIONS section 9) — letting anybody in the
    org click it would make that name decorative, which is the whole point of
    asking a named person rather than "somebody".
    """

    def post(self, request, pk):
        approval = (ApprovalRequest.objects
                    .filter(pk=pk, org=request.org, requested_of=request.user)
                    .select_related('requested_by_agent').first())
        if approval is None:
            raise Http404('No such approval')

        ApprovalService.decide(
            approval, approved=request.POST.get('decision') == 'approve',
            by=request.user)
        return render(request, 'partials/approvals/_card.html', {'approval': approval})


class TaskStreamView(OrgMemberRequiredMixin, View):
    """Server-sent events for one task, so a pane that is open while an agent
    works redraws itself instead of going stale."""

    def get(self, request, ref):
        task = _task(request, ref)
        after = int(request.GET.get('after') or 0)
        return StreamingHttpResponse(
            TaskStream(task, after=after).events(),
            content_type='text/event-stream')


def _task(request, ref):
    task = (TunnelTask.objects.filter(org=request.org, ref=ref)
            .select_related('chat', 'requester')
            .prefetch_related('task_agents__agent').first())
    if task is None:
        raise Http404('No such task')
    return task
