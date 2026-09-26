from django.db import models


class UseCase(models.TextChoices):
    """What we're telling a platform, not how — ChannelsService.notify()
    takes one of these plus context, and each adapter decides what that
    means for its own platform (a Slack reply, a Telegram message, …)."""
    TASK_CREATED     = 'task_created',     'Task created'
    TASK_MESSAGE     = 'task_message',     'Agent replied in a task chat'
    TASK_BLOCKED     = 'task_blocked',     'Task cannot proceed'
