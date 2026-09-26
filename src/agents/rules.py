import rules
from agents.constants import is_team_manager
from teams.rules import is_team_admin, is_team_member


@rules.predicate
def is_agent_team_member(user, agent):
    if agent is None:
        return False
    return is_team_member(user, agent.team)


@rules.predicate
def is_agent_team_admin(user, agent):
    if agent is None:
        return False
    return is_team_admin(user, agent.team)


@rules.predicate
def is_agent_creator(user, agent):
    if agent is None:
        return False
    return agent.created_by_id == user.id


@rules.predicate
def is_agent_internal(user, agent):
    """Platform-owned (the task/team managers) — nobody deletes these, not
    even a superuser, since the default flow depends on them existing."""
    return bool(agent and agent.is_internal)


@rules.predicate
def is_team_manager_agent(user, agent):
    """The one customizable internal agent: a team's own manager. The
    org-wide Task Manager carries no team suffix and stays admin-only."""
    return is_team_manager(agent)


# Visibility is not a second gate here on purpose: an internal agent (a
# team's own manager) is PRIVATE and owned by nobody, and everyone on the
# team still has to be able to open it. Private agents are kept out of the
# lists people browse instead — Agent.objects.visible_to(user).
rules.add_perm('agents.view_agent',   is_agent_team_member | rules.is_superuser)
rules.add_perm('agents.edit_agent',   (is_agent_team_admin | is_agent_creator | rules.is_superuser) & (~is_agent_internal | is_team_manager_agent))
rules.add_perm('agents.delete_agent', (is_agent_team_admin | is_agent_creator | rules.is_superuser) & ~is_agent_internal)
