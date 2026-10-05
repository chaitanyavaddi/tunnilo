"""Publish, pause, and run-now for a routine."""
from django.contrib import messages
from django.views import View
from django_q.tasks import async_task

from core.mixins import OrgMemberRequiredMixin
from core.queues import BACKGROUND
from routines.service import RoutineService
from routines.views._helpers import redirect_to_flow, routine_or_404


class RoutinePublishView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id):
        routine = routine_or_404(request.org, public_id)
        try:
            RoutineService.publish(routine, actor=request.user)
            messages.success(request, f'{routine.name} is live.')
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect_to_flow(routine)


class RoutinePauseView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id):
        routine = routine_or_404(request.org, public_id)
        RoutineService.pause(routine, actor=request.user)
        messages.success(request, f'{routine.name} is paused.')
        return redirect_to_flow(routine)


class RoutineRunNowView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id):
        routine = routine_or_404(request.org, public_id)
        if not routine.steps.filter(kind='work').exists():
            messages.error(request, 'Add at least one Task step before running.')
            return redirect_to_flow(routine)
        async_task(
            'routines.tasks.start_routine_run',
            routine_id=routine.pk,
            actor_id=request.user.pk,
            cluster=BACKGROUND,
        )
        messages.success(request, 'Run started.')
        return redirect_to_flow(routine, tab='runs')
