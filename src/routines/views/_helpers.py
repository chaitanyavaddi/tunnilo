"""Shared helpers for routine views — keep each view file small."""
from agents.service import AgentService
from routines.models import RoutineStep
from routines.service import RoutineService
from teams.service import TeamService


def routine_or_404(org, public_id):
    routine = RoutineService.get(org, public_id)
    if routine is None:
        from django.http import Http404
        raise Http404('No such routine')
    return routine


def flow_url(routine, **extra):
    """Back to the flow tab for this routine, optionally opening a modal."""
    query = {'routine': routine.public_id, 'tab': 'flow', **extra}
    qs = '&'.join(f'{k}={v}' for k, v in query.items() if v is not None)
    from django.urls import reverse
    return f"{reverse('routines:list')}?{qs}"


def redirect_to_flow(routine, **extra):
    from django.shortcuts import redirect
    return redirect(flow_url(routine, **extra))


def agent_picker_context(org, user, team):
    folders, loose, others = AgentService.assignable_grouped(org, user, team)
    all_agents = [a for _, agents in folders for a in agents] + list(loose) + list(others)
    return {
        'agent_folders': folders,
        'agent_loose': loose,
        'agent_others': others,
        # Drives "Who works on it": one agent on the team needs no chooser at
        # all, it's just assigned; a chooser only earns its place once there
        # is an actual choice to make.
        'agent_total': len(all_agents),
        'agent_only': all_agents[0] if len(all_agents) == 1 else None,
    }


def team_members_for(team):
    return list(TeamService.get_team_members(team))


def editing_step(routine, edit_step_id) -> RoutineStep | None:
    if not edit_step_id or not str(edit_step_id).isdigit():
        return None
    return routine.steps.filter(pk=int(edit_step_id)).first()


def schedule_rows(routine) -> list:
    """Right-pane rows. Built here so the template stays dumb."""
    if routine is None:
        return []
    rows = [
        {
            'icon': 'calendar', 'label': 'Runs',
            'value': routine.schedule_label or 'Not scheduled',
        },
        {
            'icon': 'clock', 'label': 'Next',
            'value': (routine.next_run_at.strftime('%b %-d at %-I:%M %p')
                      if routine.next_run_at else 'Not scheduled'),
        },
    ]
    if routine.uses_slack:
        rows.append({
            'icon': 'message-square', 'label': 'Slack',
            'value': 'On demand by name',
        })
    return rows
