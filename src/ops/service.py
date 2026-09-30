"""Cross-org ops reads: board tasks, product events, and django-q2 jobs.

Product facts live on `events.Event`. Worker facts live on django-q's
Success / Failure / OrmQ tables. This module is the join — one timeline a
human can read without opening Django admin.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.dateparse import parse_date

from events.models import Event
from orgs.models import Organization
from tasks.models import TunnelTask
from teams.models import Team


# How far back we scan django-q rows when matching a task_id. Pickled kwargs
# are not reliably filterable in SQL, so we walk recent rows in Python.
Q_SCAN = 800


@dataclass
class QueueHealth:
    pending: int = 0
    succeeded_1h: int = 0
    failed_1h: int = 0
    claimed_tasks: int = 0
    oldest_pending_age: str = ''


@dataclass
class TimelineItem:
    at: datetime
    source: str          # 'product' | 'queue'
    title: str
    detail: str = ''
    tone: str = 'neutral'  # neutral | accent | success | warn | danger
    icon: str = 'clock'
    event_id: Optional[int] = None
    job_id: str = ''


@dataclass
class OpsFilters:
    org_id: Optional[int] = None
    team_id: Optional[int] = None
    person_id: Optional[int] = None
    ref: str = ''
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    status: str = ''

    @classmethod
    def from_request(cls, request) -> 'OpsFilters':
        get = request.GET
        date_from = _day_start(get.get('from'))
        date_to = _day_end(get.get('to'))
        return cls(
            org_id=_int_or_none(get.get('org')),
            team_id=_int_or_none(get.get('team')),
            person_id=_int_or_none(get.get('person')),
            ref=(get.get('ref') or '').strip().upper(),
            date_from=date_from,
            date_to=date_to,
            status=(get.get('status') or '').strip(),
        )

    def query_string(self, **overrides) -> str:
        data = {
            'org': self.org_id or '',
            'team': self.team_id or '',
            'person': self.person_id or '',
            'ref': self.ref or '',
            'from': self.date_from.date().isoformat() if self.date_from else '',
            'to': self.date_to.date().isoformat() if self.date_to else '',
            'status': self.status or '',
        }
        data.update({k: ('' if v is None else v) for k, v in overrides.items()})
        parts = [f'{k}={v}' for k, v in data.items() if v not in ('', None)]
        return '&'.join(str(p) for p in parts)


@dataclass
class TaskSnapshot:
    task: TunnelTask
    assignees: list = field(default_factory=list)
    last_event: str = ''
    queue_jobs: int = 0


class OpsService:

    @staticmethod
    def organizations():
        return Organization.objects.order_by('name')

    @staticmethod
    def teams(org_id=None):
        qs = Team.objects.select_related('org').order_by('org__name', 'name')
        if org_id:
            qs = qs.filter(org_id=org_id)
        return qs

    @staticmethod
    def people(org_id=None):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        qs = User.objects.filter(is_active=True).order_by('name', 'email')
        if org_id:
            qs = qs.filter(org_memberships__org_id=org_id).distinct()
        return qs[:200]

    @staticmethod
    def queue_health(org_id=None) -> QueueHealth:
        from django_q.models import Failure, OrmQ, Success

        now = timezone.now()
        hour = now - timedelta(hours=1)
        pending = OrmQ.objects.count()
        claimed = TunnelTask.objects.filter(flow_claimed_at__isnull=False)
        if org_id:
            claimed = claimed.filter(org_id=org_id)
        return QueueHealth(
            pending=pending,
            succeeded_1h=Success.objects.filter(stopped__gte=hour).count(),
            failed_1h=Failure.objects.filter(stopped__gte=hour).count(),
            claimed_tasks=claimed.count(),
            oldest_pending_age=_pending_age() if pending else '',
        )

    @staticmethod
    def tasks(filters: OpsFilters, *, limit=80) -> list[TaskSnapshot]:
        qs = (TunnelTask.objects
              .select_related('org', 'team', 'requester', 'chat')
              .prefetch_related('task_agents__agent')
              .order_by('-updated_at', '-pk'))
        qs = _apply_task_filters(qs, filters)
        rows = list(qs[:limit])
        job_counts = _job_counts_for([t.pk for t in rows])
        snaps = []
        for task in rows:
            last = (Event.objects.filter(task_id=task.pk)
                    .order_by('-pk').values_list('summary', flat=True).first())
            snaps.append(TaskSnapshot(
                task=task,
                assignees=list(task.assigned_agents),
                last_event=last or '',
                queue_jobs=job_counts.get(task.pk, 0),
            ))
        return snaps

    @staticmethod
    def task(filters: OpsFilters, ref: str) -> Optional[TunnelTask]:
        if not ref:
            return None
        qs = TunnelTask.objects.select_related(
            'org', 'team', 'requester', 'chat', 'source_channel',
        ).prefetch_related('task_agents__agent')
        qs = _apply_task_filters(qs, filters)
        return qs.filter(ref__iexact=ref).first() or (
            TunnelTask.objects.select_related(
                'org', 'team', 'requester', 'chat', 'source_channel',
            ).prefetch_related('task_agents__agent').filter(ref__iexact=ref).first()
        )

    @staticmethod
    def timeline(task: TunnelTask) -> list[TimelineItem]:
        items: list[TimelineItem] = []
        for event in (Event.objects.filter(task=task)
                      .select_related('actor', 'agent')
                      .order_by('created_at', 'pk')):
            items.append(_item_from_event(event))
        for job in _jobs_for_task(task.pk):
            items.append(_item_from_job(job))
        items.sort(key=lambda i: (i.at, i.event_id or 0, i.job_id))
        return items

    @staticmethod
    def events_queryset(filters: OpsFilters) -> QuerySet:
        qs = Event.objects.all()
        if filters.org_id:
            qs = qs.filter(org_id=filters.org_id)
        if filters.team_id:
            qs = qs.filter(task__team_id=filters.team_id)
        if filters.person_id:
            qs = qs.filter(Q(actor_id=filters.person_id) | Q(task__requester_id=filters.person_id))
        if filters.ref:
            qs = qs.filter(task__ref__iexact=filters.ref)
        if filters.date_from:
            qs = qs.filter(created_at__gte=filters.date_from)
        if filters.date_to:
            qs = qs.filter(created_at__lte=filters.date_to)
        return qs


def _apply_task_filters(qs, filters: OpsFilters):
    if filters.org_id:
        qs = qs.filter(org_id=filters.org_id)
    if filters.team_id:
        qs = qs.filter(team_id=filters.team_id)
    if filters.person_id:
        qs = qs.filter(requester_id=filters.person_id)
    if filters.ref:
        qs = qs.filter(ref__icontains=filters.ref)
    if filters.status:
        qs = qs.filter(status=filters.status)
    if filters.date_from:
        qs = qs.filter(created_at__gte=filters.date_from)
    if filters.date_to:
        qs = qs.filter(created_at__lte=filters.date_to)
    return qs


def _item_from_event(event: Event) -> TimelineItem:
    tone = 'neutral'
    if event.type.endswith('_failed') or 'blocked' in event.type:
        tone = 'danger'
    elif event.type.endswith('_assigned') or event.type.endswith('_created'):
        tone = 'accent'
    elif event.type.endswith('_finished') or 'status_changed' in event.type:
        tone = 'success'
    who = event.actor_label
    detail_bits = [who]
    if event.payload:
        # Surface a few useful payload keys without dumping the whole blob.
        for key in ('status', 'agents', 'reason', 'tool', 'channel'):
            if key in event.payload and event.payload[key] not in (None, '', [], {}):
                detail_bits.append(f'{key}={event.payload[key]}')
    return TimelineItem(
        at=event.created_at,
        source='product',
        title=event.summary or event.type,
        detail=' · '.join(str(b) for b in detail_bits if b),
        tone=tone,
        icon=event.icon,
        event_id=event.pk,
    )


def _jobs_for_task(task_id: int) -> list:
    from django_q.models import Task

    found = []
    for row in Task.objects.order_by('-started')[:Q_SCAN]:
        if _job_matches_task(row, task_id):
            found.append(row)
    return found


def _job_counts_for(task_ids: list[int]) -> dict[int, int]:
    if not task_ids:
        return {}
    wanted = set(task_ids)
    counts = {tid: 0 for tid in task_ids}
    from django_q.models import Task
    seen = set()
    for row in Task.objects.order_by('-started')[:Q_SCAN]:
        if row.id in seen:
            continue
        seen.add(row.id)
        tid = _task_id_from_job(row)
        if tid in wanted:
            counts[tid] = counts.get(tid, 0) + 1
    return counts


def _item_from_job(job) -> TimelineItem:
    ok = bool(getattr(job, 'success', False))
    started = job.started
    stopped = job.stopped
    seconds = (stopped - started).total_seconds() if started and stopped else 0
    func = job.func or ''
    short = func.rsplit('.', 1)[-1]
    cluster = job.cluster or 'qcluster'
    kw = job.kwargs if isinstance(job.kwargs, dict) else {}

    if short == 'advance_task':
        title = f"Worker ran advance_task on cluster “{cluster}”"
        detail = f'{seconds:.1f}s · attempts {job.attempt_count} · {"ok" if ok else "failed"}'
    elif short == 'notify_task':
        use = str(kw.get('use_case') or 'notify')
        title = f"Channel notify · {use}"
        text = (kw.get('text') or '')[:120]
        detail = text or f'{seconds:.1f}s on “{cluster}”'
    else:
        title = f"Queue: {short} {'succeeded' if ok else 'failed'} on “{cluster}”"
        detail = f'{seconds:.1f}s · attempts {job.attempt_count}'

    if not ok and job.result:
        detail = f'{detail} · {str(job.result)[:160]}'
    return TimelineItem(
        at=started or stopped or timezone.now(),
        source='queue',
        title=title,
        detail=detail,
        tone='success' if ok else 'danger',
        icon='zap' if ok else 'alert',
        job_id=str(job.id),
    )


def _job_matches_task(job, task_id: int) -> bool:
    return _task_id_from_job(job) == task_id


def _task_id_from_job(job) -> Optional[int]:
    kw = job.kwargs or {}
    if isinstance(kw, dict) and kw.get('task_id') is not None:
        try:
            return int(kw['task_id'])
        except (TypeError, ValueError):
            pass
    args = job.args or ()
    if args:
        try:
            return int(args[0])
        except (TypeError, ValueError, IndexError):
            pass
    return None


def _pending_age() -> str:
    from django_q.models import OrmQ
    row = OrmQ.objects.order_by('id').first()
    if row is None:
        return ''
    # OrmQ has no created_at — lock timestamp is the closest signal.
    lock = getattr(row, 'lock', None)
    if not lock:
        return f'{OrmQ.objects.count()} waiting'
    return 'locked / in flight'


def _int_or_none(value):
    try:
        return int(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _day_start(value):
    d = parse_date(value) if value else None
    if not d:
        return None
    return timezone.make_aware(datetime.combine(d, datetime.min.time()))


def _day_end(value):
    d = parse_date(value) if value else None
    if not d:
        return None
    return timezone.make_aware(datetime.combine(d, datetime.max.time()))
