"""Shared pane context + render for Settings GET and domain POST refresh."""
from django.db.models import Count
from django.shortcuts import render
from django.utils import timezone

from settings_ui.access import (
    STUB_SECTIONS,
    can_manage_team_settings,
    default_section,
    normalize_section,
    resolve_team,
)
from teams.service import TeamService

PANE_META = {
    'general': {
        'title': 'General',
        'subtitle': 'Name and description for this team.',
    },
    'members': {
        'title': 'Members',
        'subtitle': 'People on this team and what they can do here.',
    },
    'approvals': {
        'title': 'Approvals',
        'subtitle': 'Who must approve risky tool runs on this team.',
    },
    'slack': {
        'title': 'Slack defaults',
        'subtitle': 'Default channel and mention behaviour for this team.',
    },
    'profile': {
        'title': 'Profile',
        'subtitle': 'How you appear across teams in this organization.',
    },
    'notifications': {
        'title': 'Notifications',
        'subtitle': 'What reaches you in-app and by email.',
    },
    'connected': {
        'title': 'Connected accounts',
        'subtitle': 'Personal connections agents may use as you.',
    },
    'preferences': {
        'title': 'Preferences',
        'subtitle': 'Personal defaults for this workspace.',
    },
}


def _member_rows(team, request_user):
    from agents.models import Agent

    members = list(TeamService.get_team_members(team))
    owner_counts = {
        row['owner_id']: row['n']
        for row in (
            Agent.objects.filter(team=team, owner_id__in=[m.user_id for m in members])
            .values('owner_id')
            .annotate(n=Count('id'))
        )
    }
    now = timezone.now()
    rows = []
    for membership in members:
        user = membership.user
        last = user.last_login
        if last is None:
            last_label = '—'
        elif (now - last).total_seconds() < 120:
            last_label = 'Now'
        else:
            last_label = None  # template uses naturaltime
        rows.append({
            'membership': membership,
            'user': user,
            'is_you': user.pk == request_user.pk,
            'agents_owned': owner_counts.get(user.pk, 0),
            'last_login': last,
            'last_label': last_label,
        })
    return rows


def pane_context(request, section: str | None = None) -> dict:
    org = getattr(request, 'org', None)
    user = request.user
    team = resolve_team(request)
    can_manage = can_manage_team_settings(user, org, team)
    section = normalize_section(
        section if section is not None else request.GET.get('section', ''),
        can_manage_team=can_manage,
    )
    if not section:
        section = default_section(user, org, team)

    meta = PANE_META[section]
    subtitle = meta['subtitle']
    if team is not None:
        if section == 'members':
            subtitle = f'People in {team.name} and what they can do here.'
        elif section == 'general':
            subtitle = f'Name and description for {team.name}.'

    ctx = {
        'section': section,
        'pane_title': meta['title'],
        'pane_subtitle': subtitle,
        'team': team,
        'org': org,
        'can_manage_team': can_manage,
        'is_stub': section in STUB_SECTIONS,
        'available_members': [],
        'member_rows': [],
        'profile_user': user,
    }
    if section == 'members' and team is not None:
        ctx['member_rows'] = _member_rows(team, user)
        ctx['available_members'] = list(TeamService.available_org_members(team))
    return ctx


def render_body(request, section: str | None = None):
    """Nav + pane — what `#settings-body` swaps on section change."""
    from settings_ui.templatetags.settings_tags import ACCOUNT_NAV, TEAM_NAV

    ctx = pane_context(request, section)
    ctx['team_nav_items'] = TEAM_NAV
    ctx['account_nav_items'] = ACCOUNT_NAV
    return render(request, 'partials/settings/_body.html', ctx)


def render_pane(request, section: str | None = None):
    """Inner pane only — what `#settings-pane` swaps after a domain POST."""
    return render(request, 'partials/settings/_pane.html', pane_context(request, section))
