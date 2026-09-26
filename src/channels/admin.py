from django.contrib import admin

from channels.models import ChannelConnection


@admin.register(ChannelConnection)
class ChannelConnectionAdmin(admin.ModelAdmin):
    list_display = ['org', 'platform', 'external_team_name', 'is_active', 'created_at']
    list_filter = ['platform', 'is_active']
    # Credentials are encrypted at rest and shown nowhere: an admin form that
    # renders them would put every org's bot token in one page's HTML.
    exclude = ['credentials_encrypted']
