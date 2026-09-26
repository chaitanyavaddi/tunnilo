import rules
from orgs.rules import is_org_member
from teams.models import TeamMember


@rules.predicate
def is_team_member(user, team):
    if team is None:
        return False
    return TeamMember.objects.filter(team=team, user=user).exists()


@rules.predicate
def is_team_admin(user, team):
    if team is None:
        return False
    return TeamMember.objects.filter(team=team, user=user, role=TeamMember.Role.ADMIN).exists()


# One line per capability — the whole story of who can do what.
rules.add_perm('teams.create_team',    is_org_member  | rules.is_superuser)
rules.add_perm('teams.view_team',      is_team_member | rules.is_superuser)
rules.add_perm('teams.manage_members', is_team_admin  | rules.is_superuser)
rules.add_perm('teams.edit_team',      is_team_admin  | rules.is_superuser)
rules.add_perm('teams.delete_team',    is_team_admin  | rules.is_superuser)
