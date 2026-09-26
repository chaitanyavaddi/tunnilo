from dataclasses import dataclass

from django.contrib import messages

from flows.models import PipelineStep


@dataclass
class PipelineCreateSchema:
    """Basic-info modal only — steps are added on the detail page after
    creation. Team is never a field — it's always the org's
    currently-selected team."""
    name: str
    description: str

    @classmethod
    def from_post(cls, request) -> "PipelineCreateSchema":
        POST = request.POST
        obj = cls(
            name        = POST.get('name', '').strip(),
            description = POST.get('description', '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Pipeline name is required')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
        ]
        return all(results)  # Run ALL validators, not short-circuit


@dataclass
class PipelineStepCreateSchema:
    name: str
    step_type: str
    group_id: int | None
    trigger_combinator: str
    route_value: str
    trigger_step_ids: list[int]

    @classmethod
    def from_post(cls, request) -> "PipelineStepCreateSchema":
        POST = request.POST
        raw_group = POST.get('group_id', '').strip()
        obj = cls(
            name               = POST.get('name', '').strip(),
            step_type          = POST.get('step_type', 'start').strip(),
            group_id           = int(raw_group) if raw_group.isdigit() else None,
            trigger_combinator = POST.get('trigger_combinator', 'or').strip(),
            route_value        = POST.get('route_value', '').strip(),
            trigger_step_ids   = [int(v) for v in POST.getlist('trigger_step_ids') if v.isdigit()],
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Step name is required')
            return False
        return True

    def is_valid_step_type(self) -> bool:
        if self.step_type not in PipelineStep.StepType.values:
            messages.error(self._request, 'Invalid step type')
            return False
        return True

    def is_valid_triggers(self) -> bool:
        if self.step_type == PipelineStep.StepType.START and self.trigger_step_ids:
            messages.error(self._request, "A start step can't have triggers — it's an entry point")
            return False
        if self.step_type in (PipelineStep.StepType.LISTEN, PipelineStep.StepType.ROUTER) and not self.trigger_step_ids:
            messages.error(self._request, f'A {self.step_type} step needs at least one trigger')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_step_type(),
            self.is_valid_triggers(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
