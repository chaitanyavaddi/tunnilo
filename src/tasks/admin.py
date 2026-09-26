from django.contrib import admin

from tasks.models import TunnelTask


@admin.register(TunnelTask)
class TunnelTaskAdmin(admin.ModelAdmin):
    list_display = ["ref", "org", "team", "status", "agent", "group",
                    "requester_email", "created_at"]
    list_filter = ["status", "origin"]
    search_fields = ["ref", "title", "requester_email"]
    readonly_fields = ["ref", "cron_expression"]
