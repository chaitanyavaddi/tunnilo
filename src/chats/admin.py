from django.contrib import admin

from chats.models import Chat, ChatMessage, ChatRun, ChatRunEvent


@admin.register(Chat)
class ChatAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'kind', 'agent', 'created_by', 'updated_at']
    list_filter = ['kind']
    search_fields = ['title']


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ['chat', 'role', 'kind', 'origin', 'is_error', 'created_at']
    list_filter = ['role', 'kind', 'origin', 'is_error']


@admin.register(ChatRun)
class ChatRunAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'agent', 'chat', 'status', 'duration_label', 'started_at']
    list_filter = ['status']


@admin.register(ChatRunEvent)
class ChatRunEventAdmin(admin.ModelAdmin):
    list_display = ['run', 'kind', 'label', 'seq', 'created_at']
    list_filter = ['kind']
