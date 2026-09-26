from events.commands import Envelope, EventBus, EventType


class ChatEvents:
    """Conversation facts — a message landed.

    `source` on a message event is the origin the turn arrived through. A
    subscriber mirroring conversation out to Slack needs it, or a reply that
    came *from* Slack gets echoed straight back where it came from.
    """

    @staticmethod
    def message_added(message, *, task=None, actor=None, agent=None, restated=False):
        chat = message.chat
        return EventBus.publish(Envelope.of(
            EventType.MESSAGE_ADDED, chat.org,
            summary=f'{message.speaker}: {message.preview}',
            actor=actor, agent=agent or message.agent,
            task=task or _ticket_of(chat), chat=chat,
            message_id=message.pk, role=message.role, kind=message.kind,
            source=message.origin, is_error=message.is_error, restated=restated,
            # Carried on the event rather than looked up: a subscriber that
            # mirrors conversation to Slack must not have to import chats.
            content=message.content, speaker=message.speaker,
        ))


def _ticket_of(chat):
    """The ticket this conversation is about, if any.

    A reverse one-to-one, so no import: `tasks` may not be reached from here,
    and does not need to be.
    """
    return getattr(chat, 'task', None) if chat is not None else None


class GroupEvents:
    """Roster facts. A group is a registry entry now, so these say who is on
    it and nothing about anything being said."""

    @staticmethod
    def created(group, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.GROUP_CREATED, group.org,
            summary=f'{group.name} created',
            actor=actor or group.created_by, group=group,
        ))

    @staticmethod
    def updated(group, actor=None, **changes):
        return EventBus.publish(Envelope.of(
            EventType.GROUP_UPDATED, group.org,
            summary=f'{group.name} updated',
            actor=actor, group=group, **changes,
        ))

    @staticmethod
    def deleted(group, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.GROUP_DELETED, group.org,
            summary=f'{group.name} deleted',
            actor=actor, name=group.name,
        ))

    @staticmethod
    def member_added(group, agent, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.MEMBER_ADDED, group.org,
            summary=f'{agent.name} joined {group.name}',
            actor=actor, agent=agent, group=group,
        ))

    @staticmethod
    def member_removed(group, agent, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.MEMBER_REMOVED, group.org,
            summary=f'{agent.name} left {group.name}',
            actor=actor, agent=agent, group=group,
        ))
