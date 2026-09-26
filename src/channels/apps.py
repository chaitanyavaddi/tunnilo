from django.apps import AppConfig


class ChannelsConfig(AppConfig):
    name = "channels"

    def ready(self):
        from channels.subscribers import TaskAnnouncementSubscriber, TaskConversationSubscriber
        from events.commands import EventBus, EventType

        # Not TASK_STATUS_CHANGED: a status is a fact for the board, not
        # something to say out loud. Whatever the change means for the person
        # who asked is already being said by the message right behind it.
        EventBus.subscribe(TaskAnnouncementSubscriber(),
                           EventType.TASK_CREATED, EventType.TASK_BLOCKED)
        EventBus.subscribe(TaskConversationSubscriber(), EventType.MESSAGE_ADDED)
