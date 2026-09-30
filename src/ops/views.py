from django.http import StreamingHttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.views import View

from core import sse
from events.stream import EventStream
from ops.mixins import StaffRequiredMixin
from ops.service import OpsFilters, OpsService
from tasks.models import TunnelTask

TEMPLATE = 'pages/ops/dashboard.html'
PARTIAL_QUEUE = 'partials/ops/_queue.html'
PARTIAL_LIST = 'partials/ops/_task_list.html'
PARTIAL_DETAIL = 'partials/ops/_detail.html'


def build_ops_context(request, *, org_id=None, org_locked=False,
                      form_action='', stream_url=''):
    """Shared context for platform `/ops/` and org `/org/ops/`."""
    filters = OpsFilters.from_request(request)
    if org_id is not None:
        filters.org_id = org_id
    snaps = OpsService.tasks(filters)
    selected_ref = (request.GET.get('task') or '').strip().upper()
    if not selected_ref and snaps:
        selected_ref = snaps[0].task.ref
    task = OpsService.task(filters, selected_ref) if selected_ref else None
    return {
        'filters': filters,
        'orgs': [] if org_locked else OpsService.organizations(),
        'teams': OpsService.teams(filters.org_id),
        'people': OpsService.people(filters.org_id),
        'statuses': TunnelTask.Status.choices,
        'queue': OpsService.queue_health(filters.org_id),
        'snaps': snaps,
        'task': task,
        'timeline': OpsService.timeline(task) if task else [],
        'selected_ref': selected_ref,
        'stream_after': _last_event_id(filters),
        'query': _query(filters, selected_ref),
        'org_locked': org_locked,
        'ops_form_action': form_action or request.path,
        'ops_stream_url': stream_url or reverse('ops:stream'),
    }


class OpsDashboardView(StaffRequiredMixin, View):
    """Cross-org control room: queue health + task journey + django-q jobs."""

    def get(self, request):
        return render(request, TEMPLATE, build_ops_context(request))


class OpsStreamView(StaffRequiredMixin, View):
    """Live SSE for the platform control room."""

    def get(self, request):
        return stream_ops(request, build_ops_context(request))


def stream_ops(request, base_ctx):
    filters = base_ctx['filters']
    selected_ref = base_ctx['selected_ref']
    after = int(request.GET.get('after') or 0)
    stream = EventStream(OpsService.events_queryset(filters), after_id=after)
    org_locked = base_ctx.get('org_locked', False)
    form_action = base_ctx.get('ops_form_action') or request.path
    stream_url = base_ctx.get('ops_stream_url') or reverse('ops:stream')

    def frames():
        yield sse.comment('ops')
        for batch, is_heartbeat in stream.follow():
            if is_heartbeat:
                yield sse.comment('heartbeat')
                continue
            live = build_ops_context(
                request,
                org_id=filters.org_id,
                org_locked=org_locked,
                form_action=form_action,
                stream_url=stream_url,
            )
            if selected_ref:
                live['selected_ref'] = selected_ref
                live['task'] = OpsService.task(filters, selected_ref)
                live['timeline'] = (
                    OpsService.timeline(live['task']) if live['task'] else [])
                live['query'] = _query(filters, selected_ref)
            live['stream_after'] = stream.last_id
            yield sse.partial(
                render_to_string(PARTIAL_QUEUE, live, request=request),
                target='#ops-queue', swap='outerHTML')
            yield sse.partial(
                render_to_string(PARTIAL_LIST, live, request=request),
                target='#ops-task-list', swap='outerHTML')
            yield sse.partial(
                render_to_string(PARTIAL_DETAIL, live, request=request),
                target='#ops-detail', swap='outerHTML')
        yield sse.partial(
            render_to_string('partials/ops/_stream.html', {
                'query': _query(filters, selected_ref),
                'stream_after': stream.last_id,
                'ops_stream_url': stream_url,
            }, request=request),
            target='#ops-stream', swap='outerHTML')

    return StreamingHttpResponse(frames(), content_type='text/event-stream')


def _last_event_id(filters: OpsFilters) -> int:
    last = (OpsService.events_queryset(filters)
            .order_by('-pk').values_list('pk', flat=True).first())
    return last or 0


def _query(filters: OpsFilters, task_ref: str = '') -> str:
    base = filters.query_string()
    # Org-locked pages shouldn't put org= in the query — it's implied.
    if task_ref:
        return f'{base}&task={task_ref}' if base else f'task={task_ref}'
    return base
