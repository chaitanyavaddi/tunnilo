from django.contrib import admin

from events.models import Event


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ('type', 'summary', 'org', 'task', 'agent', 'created_at')
    list_filter = ('type', 'org')
    search_fields = ('summary', 'type')
    readonly_fields = ('created_at',)
