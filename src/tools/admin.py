from django.contrib import admin
from .models import Tool


@admin.register(Tool)
class ToolAdmin(admin.ModelAdmin):
    list_display = ["name", "org", "kind", "is_active", "created_at"]
    search_fields = ["name", "slug"]
    list_filter = ["kind", "is_active"]
