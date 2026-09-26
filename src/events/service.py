from events.models import Event

# The activity pane is a recent-history view, not an audit export.
ACTIVITY_LIMIT = 200


class EventService:
    @staticmethod
    def for_task(task):
        return list(
            Event.objects.filter(task=task)
            .select_related('actor', 'agent')
            .order_by('created_at', 'pk')[:ACTIVITY_LIMIT]
        )

    @staticmethod
    def for_chat(chat):
        return list(
            Event.objects.filter(chat=chat)
            .select_related('actor', 'agent')
            .order_by('created_at', 'pk')[:ACTIVITY_LIMIT]
        )

    @staticmethod
    def recent(org):
        return list(
            Event.objects.filter(org=org)
            .select_related('actor', 'agent', 'task')
            .order_by('-created_at', '-pk')[:ACTIVITY_LIMIT]
        )
