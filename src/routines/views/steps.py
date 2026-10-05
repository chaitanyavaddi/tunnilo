"""Add, update, delete and reorder routine steps."""
from django.http import Http404
from django.shortcuts import render
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from routines.models import RoutineStep
from routines.schemas import AddStepData, ReorderStepData, StepUpdateData
from routines.service import RoutineStepService
from routines.views._helpers import (
    agent_picker_context,
    redirect_to_flow,
    routine_or_404,
)


class RoutineStepAddView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id):
        routine = routine_or_404(request.org, public_id)
        data = AddStepData.from_post(request.POST)
        if not data.is_valid():
            return redirect_to_flow(routine)
        step = RoutineStepService.add(routine, data.kind)
        return redirect_to_flow(routine, edit_step=step.pk)


class RoutineStepUpdateView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id, step_id):
        routine = routine_or_404(request.org, public_id)
        step = _step_or_404(routine, step_id)
        data = StepUpdateData.from_post(request.POST)
        if not data.is_valid_for(step.kind):
            return redirect_to_flow(routine, edit_step=step.pk)
        RoutineStepService.update(step, data)
        return redirect_to_flow(routine)


class RoutineStepDeleteView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id, step_id):
        routine = routine_or_404(request.org, public_id)
        step = _step_or_404(routine, step_id)
        RoutineStepService.delete(step)
        return redirect_to_flow(routine)


class RoutineStepReorderView(OrgMemberRequiredMixin, View):
    """HTMX endpoint — swaps the flow column after a drag reorder."""

    def post(self, request, public_id):
        routine = routine_or_404(request.org, public_id)
        data = ReorderStepData.from_post(request.POST)
        if data is not None:
            RoutineStepService.reorder(routine, data.step_ids)
        routine = routine_or_404(request.org, public_id)
        ctx = {
            'routine': routine,
            'edit_step': None,
        }
        ctx.update(agent_picker_context(request.org, request.user, routine.team))
        return render(request, 'partials/routines/_flow.html', ctx)


def _step_or_404(routine, step_id) -> RoutineStep:
    step = routine.steps.filter(pk=step_id).first()
    if step is None:
        raise Http404('No such step')
    return step
