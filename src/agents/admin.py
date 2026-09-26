from django.contrib import admin

from agents.models import (
    Agent, AgentFolder, AgentGroup, AgentGroupAgent, Operation,
    OperationKnowledge, OperationTool,
)


class OperationToolInline(admin.TabularInline):
    model = OperationTool
    extra = 0


class OperationKnowledgeInline(admin.TabularInline):
    model = OperationKnowledge
    extra = 0


class AgentGroupAgentInline(admin.TabularInline):
    model = AgentGroupAgent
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


@admin.register(AgentGroup)
class AgentGroupAdmin(admin.ModelAdmin):
    list_display = ['name', 'org', 'team', 'is_internal', 'created_at']
    list_filter = ['is_internal']
    search_fields = ['name', 'slug', 'goal']
    prepopulated_fields = {'slug': ('name',)}
    inlines = [AgentGroupAgentInline]


@admin.register(AgentFolder)
class AgentFolderAdmin(admin.ModelAdmin):
    list_display = ['name', 'team', 'owner', 'created_at']
