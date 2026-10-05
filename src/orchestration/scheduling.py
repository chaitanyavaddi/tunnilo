from django_q.models import Schedule

from core.queues import BACKGROUND
from events.commands import Subscriber
from tasks.models import TunnelTask

# One schedule row per ticket, addressed by the ticket's own ref so a second
# save replaces its schedule instead of stacking another one beside it.
NAME_PREFIX = 'tunneltask'


class TaskScheduleSubscriber(Subscriber):
    """Keeps a ticket's repeat setting and the scheduler in step.

    The cron string on the ticket is what a person chose; this is what makes it
    actually fire. Split from `tasks` on purpose — an entity app records a
    preference, deciding that the preference means a background job is
    orchestration's call.
    """

    def handle(self, envelope):
        task_id = envelope.task_id or envelope.payload.get('task_id')
        task = TunnelTask.objects.filter(pk=task_id).first()
        if task is not None:
            TaskScheduler.sync(task)
        elif task_id:
            # The ticket is gone (a delete event) — its schedule has to go
            # with it, since django-q's own table knows nothing about our FKs.
            Schedule.objects.filter(name=f'{NAME_PREFIX}:{task_id}').delete()


class TaskScheduler:
    @staticmethod
    def name_for(task) -> str:
        return f'{NAME_PREFIX}:{task.pk}'

    @staticmethod
    def sync(task) -> Schedule:
        """Create, update or remove this ticket's schedule to match its own
        cron expression. Idempotent, so it is safe to call on every save."""
        name = TaskScheduler.name_for(task)
        if not task.cron_expression:
            Schedule.objects.filter(name=name).delete()
            return None

        schedule, _ = Schedule.objects.update_or_create(
            name=name,
            defaults=dict(
                func='orchestration.tasks.run_scheduled_task',
                kwargs=repr({'task_id': task.pk}),
                schedule_type=Schedule.CRON,
                cron=task.cron_expression,
                repeats=-1,
                cluster=BACKGROUND,
            ),
        )
        return schedule

    @staticmethod
    def clear(task) -> None:
        Schedule.objects.filter(name=TaskScheduler.name_for(task)).delete()
