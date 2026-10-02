from django.db import models


class EventType(models.TextChoices):
    """Every event this platform can emit, in one place.

    `<namespace>:<subject>_<verb>` — namespace is the app that owns the fact,
    verb is past tense. The `engine:` namespace is CrewAI's own run lifecycle
    translated into our vocabulary (see events.translators), so a consumer
    never has to know a Frame from an Envelope.
    """

    MESSAGE_ADDED   = 'chats:message_added',   'Message added'

    MESSAGE_RECEIVED = 'channels:message_received', 'Inbound message received'


    TEAM_CREATED    = 'teams:team_created',    'Team created'

    TASK_CREATED        = 'tasks:task_created',        'Task created'
    TASK_UPDATED        = 'tasks:task_updated',        'Task updated'
    TASK_DELETED        = 'tasks:task_deleted',        'Task deleted'
    TASK_ASSIGNED       = 'tasks:task_assigned',       'Task assigned'
    TASK_STATUS_CHANGED = 'tasks:task_status_changed', 'Task status changed'
    TASK_SCHEDULED      = 'tasks:task_scheduled',      'Task scheduled'
    TASK_BLOCKED        = 'tasks:task_blocked',        'Task blocked'

    ROUTINE_SCHEDULED = 'routines:routine_scheduled', 'Routine scheduled'
    ROUTINE_DELETED   = 'routines:routine_deleted',   'Routine deleted'
    ROUTINE_PUBLISHED = 'routines:routine_published', 'Routine published'
    ROUTINE_PAUSED    = 'routines:routine_paused',    'Routine paused'

    CREW_STARTED   = 'engine:crew_started',   'Crew started'
    CREW_FINISHED  = 'engine:crew_finished',  'Crew finished'
    AGENT_STARTED  = 'engine:agent_started',  'Agent started'
    AGENT_FINISHED = 'engine:agent_finished', 'Agent finished'
    TOOL_CALLED    = 'engine:tool_called',    'Tool called'
    RUN_FAILED     = 'engine:run_failed',     'Run failed'


# The glyph the activity feed draws for each event.
#
# Names come from core.icons — the set lifted from the design boards — not
# from Lucide. The old names here (circle-play, octagon-alert, users-round,
# wrench) had no equivalent in the new set and rendered as empty circles,
# which is the failure mode an icon lookup should never have: a missing glyph
# looks like a bug in the data rather than in the mapping.
EVENT_ICONS = {
    EventType.MESSAGE_ADDED:       'message-square',
    EventType.MESSAGE_RECEIVED:    'at-sign',
    EventType.TEAM_CREATED:        'users',
    EventType.TASK_CREATED:        'plus',
    EventType.TASK_UPDATED:        'pencil',
    EventType.TASK_DELETED:        'trash',
    EventType.TASK_ASSIGNED:       'bot',
    EventType.TASK_STATUS_CHANGED: 'check',
    EventType.TASK_SCHEDULED:      'calendar',
    EventType.TASK_BLOCKED:        'alert',
    EventType.ROUTINE_SCHEDULED:   'calendar',
    EventType.ROUTINE_DELETED:     'trash',
    EventType.ROUTINE_PUBLISHED:   'check',
    EventType.ROUTINE_PAUSED:      'clock',
    EventType.CREW_STARTED:        'users',
    EventType.CREW_FINISHED:       'users',
    EventType.AGENT_STARTED:       'bot',
    EventType.AGENT_FINISHED:      'bot',
    EventType.TOOL_CALLED:         'tool',
    EventType.RUN_FAILED:          'alert',
}

DEFAULT_ICON = 'clock'


def icon_for(event_type: str) -> str:
    return EVENT_ICONS.get(event_type, DEFAULT_ICON)


def namespace_of(event_type: str) -> str:
    return event_type.split(':', 1)[0] if ':' in event_type else ''
