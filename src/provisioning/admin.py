from django.contrib import admin

from provisioning.models import CrewDefinition


@admin.register(CrewDefinition)
class CrewDefinitionAdmin(admin.ModelAdmin):
    list_display = ['name', 'org', 'key', 'is_active', 'updated_at']
    list_filter = ['key', 'is_active', 'org']
    search_fields = ['name', 'goal', 'instruction']
    readonly_fields = ['created_at', 'updated_at']
