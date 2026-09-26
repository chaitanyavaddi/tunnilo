from rules.contrib.views import PermissionRequiredMixin

from core.mixins import OrgMemberRequiredMixin


class PlatformPermissionRequiredMixin(OrgMemberRequiredMixin, PermissionRequiredMixin):
    """The platform's own agents and briefs belong to the org, so permission
    is checked against the org rather than against a row — the same shape
    channels uses for connecting a workspace, and for the same reason: the row
    may not exist until the page asks for it."""

    permission_required = 'provisioning.view_platform'

    def get_permission_object(self):
        return self.request.org
