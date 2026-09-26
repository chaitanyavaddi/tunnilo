from chats.models import Chat
from core.mixins import org_scoped_permission_mixin

ChatPermissionRequiredMixin = org_scoped_permission_mixin(
    Chat, lookup_kwarg='chat_id', attr_name='chat', filter_field='pk',
    queryset=Chat.objects.select_related('agent'),
)
