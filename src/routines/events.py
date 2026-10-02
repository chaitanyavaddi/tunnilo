"""Facts about a routine that other apps react to — schedule sync, activity."""
from events.commands import Envelope, EventBus, EventType


class RoutineEvents:

    @staticmethod
    def scheduled(routine, actor=None):
        """Preference or status changed — orchestration re-syncs django-q."""
        return EventBus.publish(Envelope.of(
            EventType.ROUTINE_SCHEDULED, routine.org,
            summary=f'{routine.name}: {routine.trigger_label}'[:500],
            actor=actor,
            routine_id=routine.pk,
            cron=routine.cron_expression,
            status=routine.status,
            timezone=routine.schedule_timezone,
        ))

    @staticmethod
    def deleted(org, routine_id, name='', actor=None):
        return EventBus.publish(Envelope.of(
            EventType.ROUTINE_DELETED, org,
            summary=f'{name or "Routine"} deleted',
            actor=actor, routine_id=routine_id,
        ))

    @staticmethod
    def published(routine, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.ROUTINE_PUBLISHED, routine.org,
            summary=f'{routine.name} published',
            actor=actor, routine_id=routine.pk,
        ))

    @staticmethod
    def paused(routine, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.ROUTINE_PAUSED, routine.org,
            summary=f'{routine.name} paused',
            actor=actor, routine_id=routine.pk,
        ))
