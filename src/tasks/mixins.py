from core.mixins import org_scoped_permission_mixin
from tasks.models import TunnelTask

TunnelTaskPermissionRequiredMixin = org_scoped_permission_mixin(
    TunnelTask, lookup_kwarg='ref', attr_name='task', filter_field='ref',
)
