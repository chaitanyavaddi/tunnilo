from django.apps import AppConfig


class AgentsConfig(AppConfig):
    name = "agents"

    def ready(self):
        from chats.services import TurnToolRegistry
        TurnToolRegistry.register('agents.tool_providers.AccessRequestToolProvider')
