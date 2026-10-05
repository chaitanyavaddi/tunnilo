"""Trigger card: schedule or Slack."""
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from routines.schemas import TriggerUpdateData
from routines.service import RoutineTriggerService
from routines.views._helpers import redirect_to_flow, routine_or_404


class RoutineTriggerUpdateView(OrgMemberRequiredMixin, View):

    def post(self, request, public_id):
        routine = routine_or_404(request.org, public_id)
        data = TriggerUpdateData.from_post(request.POST)
        if not data.is_valid():
            return redirect_to_flow(routine, edit='trigger')
        RoutineTriggerService.update(routine, data)
        return redirect_to_flow(routine)
