from django.apps import AppConfig


class OrchestrationConfig(AppConfig):
    name = 'orchestration'

    def ready(self):
        from chats.services import TurnToolRegistry
        from events.commands import EventBus, EventType
        from orchestration.scheduling import TaskScheduleSubscriber
        from orchestration.subscribers import (
            AmendedRequestSubscriber, ChatReplySubscriber,
            InboundMessageSubscriber, TaskIntakeSubscriber,
        )

        EventBus.subscribe(InboundMessageSubscriber(), EventType.MESSAGE_RECEIVED)
        EventBus.subscribe(TaskIntakeSubscriber(), EventType.TASK_CREATED)
        EventBus.subscribe(ChatReplySubscriber(), EventType.MESSAGE_ADDED)
        EventBus.subscribe(AmendedRequestSubscriber(), EventType.TASK_UPDATED)
        EventBus.subscribe(TaskScheduleSubscriber(),
                           EventType.TASK_SCHEDULED, EventType.TASK_DELETED)

        # By path, not by instance: these providers' tools subclass CrewAI's
        # BaseTool, and importing them here would pull that whole tree into
        # every boot. See chats.services.turn_tools.
        TurnToolRegistry.register('orchestration.tools.providers.TaskToolProvider')
        TurnToolRegistry.register('orchestration.tools.providers.ManagerToolProvider')
