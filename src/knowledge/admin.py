from django.contrib import admin
from .models import KnowledgeSource


@admin.register(KnowledgeSource)
class KnowledgeSourceAdmin(admin.ModelAdmin):
    list_display = ["name", "org", "kind", "status", "level", "is_active", "created_at"]
    search_fields = ["name", "slug"]
    list_filter = ["kind", "status", "level", "is_active"]
