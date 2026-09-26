from django.contrib import admin

from agents.models import (
    Agent, AgentFolder, Operation, OperationKnowledge, OperationTool,
)


class OperationToolInline(admin.TabularInline):
    model = OperationTool
    extra = 0


class OperationKnowledgeInline(admin.TabularInline):
    model = OperationKnowledge
    extra = 0


@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = ['name', 'org', 'team', 'owner', 'status', 'visibility', 'is_internal', 'created_at']
    search_fields = ['name', 'slug', 'role']
    list_filter = ['status', 'visibility', 'team', 'is_internal']


@admin.register(Operation)
class OperationAdmin(admin.ModelAdmin):
    list_display = ['name', 'agent', 'is_enabled', 'order', 'updated_at']
    list_filter = ['is_enabled']
    search_fields = ['name', 'slug', 'description']
    inlines = [OperationToolInline, OperationKnowledgeInline]


@admin.register(AgentFolder)
class AgentFolderAdmin(admin.ModelAdmin):
    list_display = ['name', 'team', 'owner', 'created_at']
