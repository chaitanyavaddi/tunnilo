from dataclasses import dataclass
from django.contrib import messages

from agents.models import Agent


@dataclass
class AgentCreateSchema:
    """Basic-info modal only — name/role/goal/visibility. Everything else
    (backstory, LLM config, operations, behavior flags) is
    configured on the detail page after creation. Team is never a field here —
    it's always the org's currently-selected team (see
    core.mixins.OrgMemberRequiredMixin)."""
    name: str
    role: str
    goal: str
    visibility: str

    @classmethod
    def from_post(cls, request) -> "AgentCreateSchema":
        POST = request.POST
        obj = cls(
            name       = POST.get('name', '').strip(),
            role       = POST.get('role', '').strip(),
            goal       = POST.get('goal', '').strip(),
            visibility = POST.get('visibility', Agent.Visibility.PRIVATE).strip(),
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Agent name is required')
            return False
        return True

    def is_valid_role(self) -> bool:
        if not self.role:
            messages.error(self._request, 'Role is required')
            return False
        return True

    def is_valid_goal(self) -> bool:
        if not self.goal:
            messages.error(self._request, 'Goal is required')
            return False
        return True

    def is_valid_visibility(self) -> bool:
        if self.visibility not in Agent.Visibility.values:
            messages.error(self._request, 'Pick either Public or Private')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_role(),
            self.is_valid_goal(),
            self.is_valid_visibility(),
        ]
        return all(results)  # Run ALL validators, not short-circuit


@dataclass
class AgentEditSchema:
    """The detail page's full form — everything the create modal doesn't ask."""
    name: str
    role: str
    goal: str
    backstory: str
    llm_model: str
    visibility: str
    status: str
    allow_delegation: bool
    memory_enabled: bool
    verbose: bool
    cache_enabled: bool

    @classmethod
    def from_post(cls, request) -> "AgentEditSchema":
        POST = request.POST
        obj = cls(
            name             = POST.get('name', '').strip(),
            role             = POST.get('role', '').strip(),
            goal             = POST.get('goal', '').strip(),
            backstory        = POST.get('backstory', '').strip(),
            llm_model        = POST.get('llm_model', 'openai/gpt-4o').strip(),
            visibility       = POST.get('visibility', Agent.Visibility.PRIVATE).strip(),
            status           = POST.get('status', Agent.Status.DRAFT).strip(),
            allow_delegation = POST.get('allow_delegation') == 'on',
            memory_enabled   = POST.get('memory_enabled') == 'on',
            verbose          = POST.get('verbose') == 'on',
            cache_enabled    = POST.get('cache_enabled') == 'on',
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Agent name is required')
            return False
        return True

    def is_valid_role(self) -> bool:
        if not self.role:
            messages.error(self._request, 'Role is required')
            return False
        return True

    def is_valid_goal(self) -> bool:
        if not self.goal:
            messages.error(self._request, 'Goal is required')
            return False
        return True

    def is_valid_visibility(self) -> bool:
        if self.visibility not in Agent.Visibility.values:
            messages.error(self._request, 'Pick either Public or Private')
            return False
        return True

    def is_valid_status(self) -> bool:
        if self.status not in Agent.Status.values:
            messages.error(self._request, f'"{self.status}" is not a valid status')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_role(),
            self.is_valid_goal(),
            self.is_valid_visibility(),
            self.is_valid_status(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
