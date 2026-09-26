import rules

from orgs.rules import is_org_admin

# The platform's own agents and crew briefs. An org admin tunes their own
# organisation's; nobody else sees them at all.
rules.add_perm('provisioning.view_platform', is_org_admin | rules.is_superuser)
rules.add_perm('provisioning.edit_platform', is_org_admin | rules.is_superuser)
