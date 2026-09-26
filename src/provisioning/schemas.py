from dataclasses import dataclass

from django.contrib import messages


@dataclass
class PlatformAgentSchema:
    """A platform agent is a CrewAI Agent, so editing one is editing
    role/goal/backstory. Its playbook is an Operation, written on the agent's
    own page like every other one."""
    role: str
    goal: str
    backstory: str
    llm_model: str

    @classmethod
    def from_post(cls, request) -> 'PlatformAgentSchema':
        POST = request.POST
        obj = cls(
            role      = POST.get('role', '').strip(),
            goal      = POST.get('goal', '').strip(),
            backstory = POST.get('backstory', '').strip(),
            llm_model = POST.get('llm_model', '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_role(self) -> bool:
        if not self.role:
            messages.error(self._request, 'Role is required — it is how coworkers address this agent')
            return False
        return True

    def is_valid_goal(self) -> bool:
        if not self.goal:
            messages.error(self._request, 'Goal is required — routing is judged against it')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_role(),
            self.is_valid_goal(),
        ]
        return all(results)  # Run ALL validators, not short-circuit


@dataclass
class CrewDefinitionSchema:
    name: str
    goal: str
    instruction: str
    expected_output: str

    @classmethod
    def from_post(cls, request) -> 'CrewDefinitionSchema':
        POST = request.POST
        obj = cls(
            name            = POST.get('name', '').strip(),
            goal            = POST.get('goal', '').strip(),
            instruction     = POST.get('instruction', '').strip(),
            expected_output = POST.get('expected_output', '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Name is required')
            return False
        return True

    def is_valid_instruction(self) -> bool:
        if not self.instruction:
            messages.error(self._request, 'The brief is required — it is what the crew is asked')
            return False
        return True

    def is_valid_expected_output(self) -> bool:
        if not self.expected_output:
            messages.error(self._request, 'The output contract is required — the step reads the answer against it')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_instruction(),
            self.is_valid_expected_output(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
