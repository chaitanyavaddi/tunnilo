import rules
from orgs.rules import is_org_admin, is_org_member


@rules.predicate
def is_connection_org_admin(user, connection):
    if connection is None:
        return False
    return is_org_admin(user, connection.org)


# manage_connection is checked against the org itself (connect-time — the
# connection doesn't exist yet); disconnect_connection is checked against the
# ChannelConnection object once it does. Two names because the two views pass
# two different object types to has_perm().
rules.add_perm('channels.view_connection',       is_org_member | rules.is_superuser)
rules.add_perm('channels.manage_connection',     is_org_admin  | rules.is_superuser)
rules.add_perm('channels.disconnect_connection', is_connection_org_admin | rules.is_superuser)
