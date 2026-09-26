from django.contrib import admin

from flows.models import Pipeline, PipelineStep, PipelineStepTrigger


@admin.register(Pipeline)
class PipelineAdmin(admin.ModelAdmin):
    list_display = ['name', 'org', 'team', 'status', 'created_at']
    search_fields = ['name', 'slug']
    list_filter = ['status', 'team']


@admin.register(PipelineStep)
class PipelineStepAdmin(admin.ModelAdmin):
    list_display = ['name', 'pipeline', 'step_type', 'group', 'order']
    list_filter = ['step_type']


@admin.register(PipelineStepTrigger)
class PipelineStepTriggerAdmin(admin.ModelAdmin):
    list_display = ['trigger_step', 'step', 'created_at']
