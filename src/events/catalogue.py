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

    GROUP_CREATED   = 'groups:group_created',  'Group created'
    GROUP_UPDATED   = 'groups:group_updated',  'Group updated'
    GROUP_DELETED   = 'groups:group_deleted',  'Group deleted'
    MEMBER_ADDED    = 'groups:member_added',   'Group member added'
    MEMBER_REMOVED  = 'groups:member_removed', 'Group member removed'

    TEAM_CREATED    = 'teams:team_created',    'Team created'

    TASK_CREATED        = 'tasks:task_created',        'Task created'
    TASK_UPDATED        = 'tasks:task_updated',        'Task updated'
    TASK_DELETED        = 'tasks:task_deleted',        'Task deleted'
    TASK_ASSIGNED       = 'tasks:task_assigned',       'Task assigned'
    TASK_STATUS_CHANGED = 'tasks:task_status_changed', 'Task status changed'
    TASK_SCHEDULED      = 'tasks:task_scheduled',      'Task scheduled'
    TASK_BLOCKED        = 'tasks:task_blocked',        'Task blocked'

    CREW_STARTED   = 'engine:crew_started',   'Crew started'
    CREW_FINISHED  = 'engine:crew_finished',  'Crew finished'
    AGENT_STARTED  = 'engine:agent_started',  'Agent started'
    AGENT_FINISHED = 'engine:agent_finished', 'Agent finished'
    TOOL_CALLED    = 'engine:tool_called',    'Tool called'
    RUN_FAILED     = 'engine:run_failed',     'Run failed'


# The glyph the activity feed draws for each event, by namespace then type.
EVENT_ICONS = {
    EventType.MESSAGE_ADDED:       'message-square',
    EventType.MESSAGE_RECEIVED:    'plug',
    EventType.GROUP_CREATED:       'users-round',
    EventType.GROUP_UPDATED:       'users-round',
    EventType.GROUP_DELETED:       'users-round',
    EventType.MEMBER_ADDED:        'user-plus',
    EventType.MEMBER_REMOVED:      'user-plus',
    EventType.TEAM_CREATED:        'users',
    EventType.TASK_CREATED:        'circle-play',
    EventType.TASK_UPDATED:        'pencil',
    EventType.TASK_DELETED:        'circle-stop',
    EventType.TASK_ASSIGNED:       'bot',
    EventType.TASK_STATUS_CHANGED: 'circle-check',
    EventType.TASK_SCHEDULED:      'calendar',
    EventType.TASK_BLOCKED:        'octagon-alert',
    EventType.CREW_STARTED:        'users-round',
    EventType.CREW_FINISHED:       'users-round',
    EventType.AGENT_STARTED:       'bot',
    EventType.AGENT_FINISHED:      'bot',
    EventType.TOOL_CALLED:         'wrench',
    EventType.RUN_FAILED:          'circle-stop',
}

DEFAULT_ICON = 'clock'


def icon_for(event_type: str) -> str:
    return EVENT_ICONS.get(event_type, DEFAULT_ICON)


def namespace_of(event_type: str) -> str:
    return event_type.split(':', 1)[0] if ':' in event_type else ''
