import rules
from orgs.rules import is_org_admin, is_org_member


@rules.predicate
def is_source_creator(user, source):
    if source is None:
        return False
    return source.created_by_id == user.id


@rules.predicate
def is_source_org_admin(user, source):
    if source is None:
        return False
    return is_org_admin(user, source.org)


rules.add_perm('knowledge.create_source', is_org_member | rules.is_superuser)
rules.add_perm('knowledge.view_source',   is_org_member | rules.is_superuser)
rules.add_perm('knowledge.edit_source',   is_source_creator | is_source_org_admin | rules.is_superuser)
rules.add_perm('knowledge.delete_source', is_source_creator | is_source_org_admin | rules.is_superuser)
