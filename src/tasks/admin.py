from django.contrib import admin

from tasks.models import TaskAgent, TaskArtifact, TunnelTask


class TaskAgentInline(admin.TabularInline):
    model = TaskAgent
    extra = 0
    autocomplete_fields = ['agent']


@admin.register(TunnelTask)
class TunnelTaskAdmin(admin.ModelAdmin):
    # `assignee_label` rather than a column per agent: a task can carry
    # several, and a list_display cell has to render one string.
    list_display = ["ref", "org", "team", "kind", "status", "assignee_label",
                    "requester_email", "created_at"]
    list_filter = ["status", "kind", "origin"]
    search_fields = ["ref", "title", "requester_email"]
    readonly_fields = ["ref", "cron_expression"]
    inlines = [TaskAgentInline]


@admin.register(TaskArtifact)
class TaskArtifactAdmin(admin.ModelAdmin):
    list_display = ['original_name', 'kind', 'org', 'task', 'size', 'created_at']
    list_filter = ['kind']
    search_fields = ['storage_key', 'url', 'original_name']
