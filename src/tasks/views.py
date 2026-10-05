"""The Tasks list and its pane.

Five fixed-height status sections that scroll independently (DECISIONS
section 7), and a 420px pane for whichever task is selected. Selection is
`?task=REF`, so a task somebody is looking at is a URL they can send.

The board (kanban) view is a secondary view with no detail pane and is built
after the list.
"""
import secrets
from datetime import timedelta

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views import View

from agents.models import Agent
from agents.service import AgentService
from chats.services import ChatService
from core.mixins import OrgMemberRequiredMixin
from engine.commands import missing_credential
from events.commands import EventService
from tasks.activity import ActivityFeed
from tasks.approvals import ApprovalRequest, ApprovalService
from tasks.models import TaskAttachment, TunnelTask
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


def _filter_label(selected_ids, items, *, empty, one, many):
    """Button text for a multi-select filter dropdown.

    Resolved in the view so the toolbar template can pass a plain string into
    the cotton dropdown — a `{% for %}` inside a cotton attribute is parsed as
    part of the tag and nests the rest of the page into the dropdown slot.
    """
    if not selected_ids:
        return empty
    if len(selected_ids) == 1:
        only = next(iter(selected_ids))
        for item in items:
            if getattr(item, 'pk', None) == only or getattr(
                    getattr(item, 'user', None), 'pk', None) == only:
                return one(item)
        return empty
    return many(len(selected_ids))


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

        member_ids = _ids(request, 'member')
        agent_ids = _ids(request, 'agent')

        raw = TunnelTaskService.get_board(
            request.org, team=team, date_from=date_from,
            member_ids=member_ids or None,
            agent_ids=agent_ids or None,
        )
        sections = [(status, label, items, EMPTY_COPY.get(status, 'Nothing here.'))
                    for status, label, items in raw]
        total = sum(len(items) for _, _, items in raw)
        task = _selected(request, raw)
        team_agents = Agent.objects.assignable(org=request.org, team=team).order_by('name')
        agent_folders, agent_loose, agent_others = AgentService.assignable_grouped(
            request.org, request.user, team)
        members = TeamService.get_team_members(team) if team else []

        return render(request, TEMPLATE_LIST, {
            'title': 'Tasks',
            'active': 'tasks',
            'team': team,
            'team_label': team.name if team else 'No team',
            'sections': sections,
            'total': total,
            'period': period,
            'task': task,
            'agent_folders': agent_folders,
            'agent_loose': agent_loose,
            'agent_others': agent_others,
            'new_task_draft_key': secrets.token_hex(16),
            'team_agents': team_agents,
            'members': members,
            'agents': team_agents,
            'selected_member_ids': member_ids,
            'selected_agent_ids': agent_ids,
            'member_label': _filter_label(
                member_ids, members,
                empty='Requested by', one=lambda m: m.user.display_name,
                many=lambda n: f'{n} people'),
            'agent_label': _filter_label(
                agent_ids, team_agents,
                empty='Assigned to', one=lambda a: a.name,
                many=lambda n: f'{n} agents'),
            'open_filter_menu': request.GET.get('menu', ''),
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
        # Thinking is the explore rail on a ChatRun, not a bubble — same as the
        # live TaskStream filter.
        'messages': (ChatService.messages(task.chat, include_thinking=False)
                     if pane == 'chat' and task.chat else []),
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

        draft_key = (request.POST.get('draft_key') or '').strip()
        if draft_key:
            TaskAttachment.objects.filter(
                org=request.org, draft_key=draft_key, task__isnull=True,
                uploaded_by=request.user,
            ).update(task=task)

        return redirect(f"{request.path.rstrip('new/')}?task={task.ref}")


class TaskAttachmentUploadView(OrgMemberRequiredMixin, View):
    """A file dropped on the create-task modal, before the task exists.

    Filed under `draft_key` — a token the modal makes for itself when it
    opens — rather than a task id, and TaskCreateView re-parents everything
    under that key onto the row it just made.
    """

    def post(self, request):
        f = request.FILES.get('file')
        draft_key = (request.POST.get('draft_key') or '').strip()
        if not f or not draft_key:
            return JsonResponse({'error': 'No file'}, status=400)
        if f.size > settings.TASK_ATTACHMENT_MAX_BYTES:
            limit_mb = settings.TASK_ATTACHMENT_MAX_BYTES // (1024 * 1024)
            return JsonResponse({'error': f'File is larger than {limit_mb} MB'}, status=400)

        attachment = TaskAttachment.objects.create(
            org=request.org, draft_key=draft_key, file=f,
            original_name=f.name[:255], size=f.size, uploaded_by=request.user,
        )
        return JsonResponse({
            'id': attachment.pk, 'name': attachment.original_name,
            'size': attachment.size, 'url': attachment.file.url,
        })


class TaskAttachmentDeleteView(OrgMemberRequiredMixin, View):
    def post(self, request, pk):
        attachment = TaskAttachment.objects.filter(
            pk=pk, org=request.org, uploaded_by=request.user).first()
        if attachment is None:
            raise Http404('No such attachment')
        attachment.file.delete(save=False)
        attachment.delete()
        return JsonResponse({'deleted': True})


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


class TaskAgentsUpdateView(OrgMemberRequiredMixin, View):

    def post(self, request, ref):
        task = _task(request, ref)
        team = TeamService.get_current_team(request.org, request.user)
        picked = {int(v) for v in request.POST.getlist('agents') if v.isdigit()}
        agents = list(Agent.objects.assignable(org=request.org, team=team).filter(pk__in=picked))
        TunnelTaskService.assign(task, agents, actor=request.user)
        return redirect(f"/tasks/?task={task.ref}")


class TaskConvertToRoutineView(OrgMemberRequiredMixin, View):
    """Turns a one-off task into a scheduled routine, with the same title,
    description and agent(s) already on it as its first step(s) — the
    starting point is what the task manager already knows how to do, not a
    blank routine the requester has to redescribe from scratch."""

    def post(self, request, ref):
        from routines.service import RoutineService

        task = _task(request, ref)
        team = TeamService.get_current_team(request.org, request.user)
        routine = RoutineService.create(
            request.org, team, request.user, task.title,
            description=task.raw_text, agents=task.assigned_agents)
        return redirect(f"/routines/?routine={routine.public_id}")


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


class TaskReplyView(OrgMemberRequiredMixin, View):
    """A reply typed into the task pane's composer.

    Writes the message and stops, rather than calling chats:send / ChatRunner:
    a ticket's conversation can name several agents, and only the async flow
    (orchestration.subscribers.ChatReplySubscriber, woken by the MESSAGE_ADDED
    event the write publishes) knows how to advance it — a synchronous
    single-agent run has no answer for "which of the two agents on this task
    replies to this message". What actually appears on screen arrives over the
    TaskStreamView connection the pane already holds open, so this view has
    nothing to render back.

    ChatService directly and not orchestration.intake.AppIntake, which is the
    same two lines: `tasks` is an entity app and may not import a domain one
    (import-linter). The event that drives the flow is published by
    ChatService itself, so going the short way changes nothing at runtime.
    """

    def post(self, request, ref):
        from chats.services import ChatService
        from core.conversation import Origin

        task = _task(request, ref)
        text = (request.POST.get('message') or '').strip()
        if text and task.chat_id is not None:
            ChatService.add_user_message(
                task.chat, text, user=request.user, origin=Origin.APP, task=task)
        return HttpResponse(status=204)


class TaskStreamView(OrgMemberRequiredMixin, View):
    """Server-sent events for one task, so a pane that is open while an agent
    works redraws itself instead of going stale."""

    def get(self, request, ref):
        from django.urls import reverse

        from chats.models import ChatMessage
        from events.stream import EventStream

        task = _task(request, ref)
        after = int(request.GET.get('after') or 0)
        pane = _pick(request.GET.get('pane'), PANES)
        stream = EventStream.for_task(task, after_id=after)
        # Keep the open tab across structural redraws — without pane= the
        # board falls back to chat anyway, but an Activity viewer would be
        # yanked to Chat every time status flipped mid-run.
        refresh = f"{reverse('tasks:board')}?task={task.ref}&pane={pane}"
        task_stream = TaskStream(
            task, pane=pane,
            refresh_url=refresh,
            message_of=lambda mid: (
                ChatMessage.objects.select_related('agent', 'user', 'chat').filter(pk=mid).first()
                if mid else None),
        )
        return StreamingHttpResponse(
            task_stream.frames(stream), content_type='text/event-stream')


def _task(request, ref):
    task = (TunnelTask.objects.filter(org=request.org, ref=ref)
            .select_related('chat', 'requester')
            .prefetch_related('task_agents__agent').first())
    if task is None:
        raise Http404('No such task')
    return task
