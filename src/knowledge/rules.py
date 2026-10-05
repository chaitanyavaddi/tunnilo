import rules
from orgs.rules import is_org_admin, is_org_member
from teams.models import TeamMember
from teams.rules import is_team_member


@rules.predicate
def is_source_creator(user, source):
    if source is None:
        return False
    return source.created_by_id == user.id


@rules.predicate
def is_source_org_admin(user, source):
    """Org admins see and manage every file in the org, every team's included."""
    if source is None:
        return False
    return is_org_admin(user, source.org)


@rules.predicate
def is_source_team_member(user, source):
    """A team file belongs to the whole team: any member may manage it."""
    if source is None or source.level != source.Level.TEAM:
        return False
    return is_team_member(user, source.team)


@rules.predicate
def can_edit_source_agent(user, source):
    """An agent-only file is managed by whoever may edit that agent."""
    if source is None or source.level != source.Level.AGENT:
        return False
    return user.has_perm('agents.edit_agent', source.agent)


@rules.predicate
def is_in_source_audience(user, source):
    """Sits on a team this file is available to."""
    if source is None:
        return False
    teams = TeamMember.objects.filter(user=user, team__org=source.org).values_list('team_id', flat=True)
    if source.level == source.Level.TEAM:
        return source.team_id in teams
    if source.level == source.Level.AGENT:
        return source.agent.team_id in teams
    if source.availability == source.Availability.ALL:
        return True
    return source.teams.filter(pk__in=teams).exists()


# Adding to a library: any member of a team adds to that team's (the target
# is the Team); only org admins add to the org's (the target is the Org).
rules.add_perm('knowledge.add_to_team_library', is_team_member | rules.is_superuser)
rules.add_perm('knowledge.add_to_org_library',  is_org_admin   | rules.is_superuser)

rules.add_perm('knowledge.create_source', is_org_member | rules.is_superuser)
rules.add_perm('knowledge.view_source',
               is_source_org_admin | is_in_source_audience | rules.is_superuser)
rules.add_perm('knowledge.edit_source',
               is_source_creator | is_source_org_admin | is_source_team_member
               | can_edit_source_agent | rules.is_superuser)
rules.add_perm('knowledge.delete_source',
               is_source_creator | is_source_org_admin | is_source_team_member
               | can_edit_source_agent | rules.is_superuser)
