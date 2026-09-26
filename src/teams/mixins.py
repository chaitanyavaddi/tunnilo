from core.mixins import org_scoped_permission_mixin
from teams.models import Team

TeamPermissionRequiredMixin = org_scoped_permission_mixin(
    Team, lookup_kwarg='team_slug', attr_name='team',
)
