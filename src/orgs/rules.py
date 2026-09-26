import rules
from orgs.models import OrgMember


@rules.predicate
def is_org_member(user, org):
    if org is None:
        return False
    return OrgMember.objects.filter(org=org, user=user).exists()


@rules.predicate
def is_org_admin(user, org):
    if org is None:
        return False
    return OrgMember.objects.filter(org=org, user=user, role__in=[OrgMember.Role.OWNER, OrgMember.Role.EDITOR]).exists()
