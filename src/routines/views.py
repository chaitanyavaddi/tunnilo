"""Routines: the list, the flow editor and the schedule pane.

Three columns (DECISIONS section 8). The flow editor itself lands in Phase 10;
this is the list and the shell it lives in, which is what the sidebar's
Routines destination needs to be real rather than a dead link.
"""
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from core.mixins import OrgMemberRequiredMixin, crumbs
from routines.service import RoutineService
from teams.service import TeamService


def _schedule_rows(routine) -> list:
    """The Schedule pane, as rows. Built here rather than in the template
    because "Next" needs formatting and "Posts in" needs a fallback, and a
    template that does both starts to look like a view."""
    if routine is None:
        return []
    return [
        {'icon': 'calendar', 'label': 'Runs',
         'value': routine.schedule_label or 'Not scheduled'},
        {'icon': 'clock', 'label': 'Next',
         'value': routine.next_run_at.strftime('%b %-d at %-I:%M %p') if routine.next_run_at else 'Not scheduled'},
        {'icon': 'hash', 'label': 'Posts in',
         'value': f'#{routine.post_channel_name}' if routine.post_channel_name else 'Nowhere yet'},
    ]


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
            'crumbs': crumbs(team, 'Routines'),
            'routines': routines,
            'routine': selected,
            'tab': request.GET.get('tab', 'flow'),
            'runs': list(selected.runs.all()[:10]) if selected else [],
            'schedule_rows': _schedule_rows(selected),
        })


class RoutineCreateView(OrgMemberRequiredMixin, View):
    """The New routine modal: a name, nothing else — schedule, trigger
    channel and steps are all set up in the flow editor this redirects to,
    not re-asked for here."""

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise Http404('You need to be on a team first')
        name = (request.POST.get('name') or '').strip()
        if not name:
            return redirect('routines:list')
        routine = RoutineService.create(request.org, team, request.user, name)
        return redirect(f"{reverse('routines:list')}?routine={routine.slug}")
