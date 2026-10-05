"""The routines page shell: list, selected flow, create."""
from django.http import Http404
from django.shortcuts import redirect, render
from django.views import View

from core.mixins import OrgMemberRequiredMixin, crumbs
from routines.service import RoutineService
from routines.schemas import COMMON_TIMEZONES
from routines.views._helpers import (
    agent_picker_context,
    editing_step,
    redirect_to_flow,
    schedule_rows,
    team_members_for,
)
from teams.service import TeamService


class RoutineListView(OrgMemberRequiredMixin, View):

    def get(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        routines = RoutineService.visible_to(request.org, team)
        public_id = request.GET.get('routine', '')
        selected = next((r for r in routines if str(r.public_id) == public_id), None) or (
            routines[0] if routines else None)

        edit_step = editing_step(selected, request.GET.get('edit_step', '')) if selected else None

        ctx = {
            'title': 'Routines',
            'active': 'routines',
            'team': team,
            'crumbs': crumbs(team, 'Routines'),
            'routines': routines,
            'routine': selected,
            'tab': request.GET.get('tab', 'flow'),
            'runs': list(selected.runs.all()[:10]) if selected else [],
            'schedule_rows': schedule_rows(selected),
            'edit_step': edit_step,
            'edit_trigger': request.GET.get('edit') == 'trigger',
            'publish_errors': (
                RoutineService.publish_errors(selected) if selected else []),
            'team_members': team_members_for(team) if team else [],
            'common_timezones': COMMON_TIMEZONES,
        }
        if selected and team:
            ctx.update(agent_picker_context(request.org, request.user, team))
        else:
            ctx.update({'agent_folders': [], 'agent_loose': [], 'agent_others': []})
        return render(request, 'pages/routines/detail.html', ctx)


class RoutineCreateView(OrgMemberRequiredMixin, View):
    """Name + goal — trigger and steps are set on the flow editor next."""

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise Http404('You need to be on a team first')
        name = (request.POST.get('name') or '').strip()
        goal = (request.POST.get('goal') or '').strip()
        if not name:
            return redirect('routines:list')
        routine = RoutineService.create(
            request.org, team, request.user, name, goal=goal)
        return redirect_to_flow(routine)
