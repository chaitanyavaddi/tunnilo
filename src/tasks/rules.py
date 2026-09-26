import rules
from orgs.rules import is_org_member


@rules.predicate
def is_tunnel_task_org_member(user, task):
    if task is None:
        return False
    return is_org_member(user, task.org)


# The kanban board is org-wide (a TunnelTask isn't always resolved to a team),
# so it's gated at the org level rather than per-team.
rules.add_perm('tasks.view_task',   is_tunnel_task_org_member | rules.is_superuser)
rules.add_perm('tasks.manage_task', is_tunnel_task_org_member | rules.is_superuser)
