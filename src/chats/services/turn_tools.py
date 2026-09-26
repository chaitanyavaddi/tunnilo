from abc import ABC, abstractmethod

from django.utils.module_loading import import_string


class TurnToolProvider(ABC):
    """Supplies extra tools for one conversational turn.

    The seam that lets a layer above this one — the orchestration that knows
    about tickets and manager agents — give an agent abilities `chats` has
    never heard of. Without it the runner would have to import the very thing
    that imports it.
    """

    @abstractmethod
    def tools_for(self, chat, agent) -> list:
        ...


class TurnToolRegistry:
    """Every provider, asked in turn, results concatenated.

    Providers are registered by dotted path and resolved on first use, not at
    app-ready. That is not shyness about imports: a provider's tools subclass
    `crewai.tools.BaseTool`, so importing one at boot pulls CrewAI's whole
    dependency tree into every management command, migration and page render —
    which is exactly what engine.adapters goes to lengths to avoid.
    """

    _paths: list = []
    _resolved: list = None

    @classmethod
    def register(cls, path: str) -> str:
        cls._paths.append(path)
        cls._resolved = None
        return path

    @classmethod
    def build(cls, chat, agent) -> list:
        tools = []
        for provider in cls._providers():
            tools.extend(provider.tools_for(chat, agent) or [])
        return tools

    @classmethod
    def reset(cls) -> None:
        cls._paths = []
        cls._resolved = None

    @classmethod
    def _providers(cls):
        if cls._resolved is None:
            cls._resolved = [import_string(path)() for path in cls._paths]
        return cls._resolved
