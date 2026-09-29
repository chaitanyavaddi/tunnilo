"""Who may see the TEAM block in Settings.

Presentation-only — domain POST views still enforce their own permissions.
"""
from orgs.rules import is_org_admin
from teams.service import TeamService


TEAM_SECTIONS = frozenset({'general', 'members', 'approvals', 'slack'})
ACCOUNT_SECTIONS = frozenset({
    'profile', 'notifications', 'connected', 'preferences',
})
ALL_SECTIONS = TEAM_SECTIONS | ACCOUNT_SECTIONS
STUB_SECTIONS = frozenset({
    'approvals', 'slack', 'notifications', 'connected', 'preferences',
})


def can_manage_team_settings(user, org, team) -> bool:
    if user is None or not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    if org is not None and is_org_admin(user, org):
        return True
    if team is None:
        return False
    return (
        user.has_perm('teams.edit_team', team)
        or user.has_perm('teams.manage_members', team)
    )


def resolve_team(request):
    org = getattr(request, 'org', None)
    user = getattr(request, 'user', None)
    if not org or not user or not user.is_authenticated:
        return None
    return TeamService.get_current_team(org, user)


def default_section(user, org, team) -> str:
    if can_manage_team_settings(user, org, team):
        return 'members'
    return 'profile'


def normalize_section(section: str, *, can_manage_team: bool) -> str:
    section = (section or '').strip().lower()
    if section not in ALL_SECTIONS:
        return 'members' if can_manage_team else 'profile'
    if section in TEAM_SECTIONS and not can_manage_team:
        return 'profile'
    return section
