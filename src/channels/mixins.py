from core.mixins import org_scoped_permission_mixin
from channels.models import ChannelConnection

ChannelConnectionPermissionRequiredMixin = org_scoped_permission_mixin(
    ChannelConnection, lookup_kwarg='platform', attr_name='connection', filter_field='platform',
)
