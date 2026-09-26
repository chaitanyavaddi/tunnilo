from django.contrib import admin

from skills.models import Skill


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    """A skill is the body of one agents.Operation — edited there, listed here
    so a platform playbook stays reachable by an admin."""
    list_display = ['name', 'org', 'status', 'is_internal', 'updated_at']
    search_fields = ['name', 'slug']
    list_filter = ['status', 'is_internal']
