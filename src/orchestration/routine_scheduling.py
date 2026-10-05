"""Keep a published routine's cron preference and django-q in step."""
from datetime import datetime

from croniter import croniter
from django.utils import timezone
from django_q.models import Schedule

from core.queues import BACKGROUND
from events.commands import Subscriber
from routines.models import Routine

NAME_PREFIX = 'routine'


class RoutineScheduleSubscriber(Subscriber):
    """On schedule/publish/pause/delete, sync or drop the django-q Schedule."""

    def handle(self, envelope):
        routine_id = envelope.payload.get('routine_id')
        if envelope.type.endswith('routine_deleted'):
            if routine_id:
                Schedule.objects.filter(name=f'{NAME_PREFIX}:{routine_id}').delete()
            return
        routine = Routine.objects.filter(pk=routine_id).first() if routine_id else None
        if routine is not None:
            RoutineScheduler.sync(routine)
        elif routine_id:
            Schedule.objects.filter(name=f'{NAME_PREFIX}:{routine_id}').delete()


class RoutineScheduler:
    @staticmethod
    def name_for(routine) -> str:
        return f'{NAME_PREFIX}:{routine.pk}'

    @staticmethod
    def sync(routine) -> Schedule | None:
        """Create, update or remove this routine's schedule.

        A Schedule row exists only when the routine is active, uses a schedule
        trigger, and has a non-empty cron expression.
        """
        name = RoutineScheduler.name_for(routine)
        wants = (
            routine.is_active
            and routine.uses_schedule
            and bool(routine.cron_expression)
        )
        if not wants:
            Schedule.objects.filter(name=name).delete()
            if routine.next_run_at is not None:
                routine.next_run_at = None
                routine.save(update_fields=['next_run_at', 'updated_at'])
            return None

        schedule, _ = Schedule.objects.update_or_create(
            name=name,
            defaults=dict(
                func='routines.tasks.run_scheduled_routine',
                kwargs=repr({'routine_id': routine.pk}),
                schedule_type=Schedule.CRON,
                cron=routine.cron_expression,
                repeats=-1,
                cluster=BACKGROUND,
            ),
        )
        next_at = RoutineScheduler.next_fire(routine.cron_expression)
        if routine.next_run_at != next_at:
            routine.next_run_at = next_at
            routine.save(update_fields=['next_run_at', 'updated_at'])
        return schedule

    @staticmethod
    def clear(routine) -> None:
        Schedule.objects.filter(name=RoutineScheduler.name_for(routine)).delete()

    @staticmethod
    def next_fire(cron: str) -> datetime | None:
        if not cron:
            return None
        try:
            base = timezone.now()
            itr = croniter(cron, base)
            nxt = itr.get_next(datetime)
            if timezone.is_naive(nxt):
                nxt = timezone.make_aware(nxt, timezone.get_current_timezone())
            return nxt
        except (ValueError, KeyError, TypeError):
            return None
