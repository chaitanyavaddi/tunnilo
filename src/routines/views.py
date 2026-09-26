"""Routines: the list, the flow editor and the schedule pane.

Three columns (DECISIONS section 8). The flow editor itself lands in Phase 10;
this is the list and the shell it lives in, which is what the sidebar's
Routines destination needs to be real rather than a dead link.
"""
from django.shortcuts import render
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from routines.service import RoutineService
from teams.service import TeamService


class RoutineListView(OrgMemberRequiredMixin, View):

    def get(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        routines = RoutineService.visible_to(request.org, team)
        slug = request.GET.get('routine', '')
        selected = next((r for r in routines if r.slug == slug), None) or (
            routines[0] if routines else None)
        return render(request, 'pages/routines/detail.html', {
            'title': 'Routines',
            'active': 'routines',
            'team': team,
            'team_label': team.name if team else 'No team',
            'routines': routines,
            'routine': selected,
        })
