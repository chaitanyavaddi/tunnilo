from django.contrib import admin

from routines.models import Routine, RoutineRun, RoutineStep


class RoutineStepInline(admin.TabularInline):
    model = RoutineStep
    extra = 0


@admin.register(Routine)
class RoutineAdmin(admin.ModelAdmin):
    list_display = ['name', 'org', 'team', 'status', 'schedule_label', 'owner']
    list_filter = ['status']
    search_fields = ['name', 'slug']
    prepopulated_fields = {'slug': ('name',)}
    inlines = [RoutineStepInline]


@admin.register(RoutineRun)
class RoutineRunAdmin(admin.ModelAdmin):
    list_display = ['routine', 'status', 'started_at', 'finished_at']
    list_filter = ['status']
