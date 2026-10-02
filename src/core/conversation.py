from django.db import models


class MessageRole(models.TextChoices):
    USER      = 'user',      'User'
    ASSISTANT = 'assistant', 'Assistant'
    SYSTEM    = 'system',    'System'


class MessageKind(models.TextChoices):
    MESSAGE  = 'message',  'Message'
    # An agent has paused and needs a named person to say yes. Rendered as
    # the ivory card inside the transcript rather than in a queue of its own:
    # the decision needs the conversation around it to make sense
    # (DECISIONS section 9).
    APPROVAL = 'approval', 'Approval'
    # Manager-to-member deliberation. Kept in the transcript so the reasoning
    # is auditable, rendered behind a disclosure, never replayed as history
    # and never mirrored out to a channel.
    THINKING = 'thinking', 'Thinking'


class Origin(models.TextChoices):
    """Where a turn entered the platform through.

    Lives in core rather than in chats because it travels on events: a
    subscriber in `channels` has to know that a reply came from Slack so it
    doesn't echo it back into the thread it arrived in, and it must not have
    to import a domain app to find that out.
    """
    APP      = 'app',      'App'
    SLACK    = 'slack',    'Slack'
    WHATSAPP = 'whatsapp', 'WhatsApp'
    TELEGRAM = 'telegram', 'Telegram'
    EMAIL    = 'email',    'Email'
    ROUTINE  = 'routine',  'Routine'


ORIGIN_ICONS = {
    Origin.APP:      'message-square',
    Origin.SLACK:    'slack',
    Origin.WHATSAPP: 'message-circle',
    Origin.TELEGRAM: 'send',
    Origin.EMAIL:    'mail',
    Origin.ROUTINE:  'routines',
}


def origin_icon(origin: str) -> str:
    return ORIGIN_ICONS.get(origin, 'message-square')
