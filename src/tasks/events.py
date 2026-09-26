from events.commands import Envelope, EventBus, EventType


class TaskEvents:
    """Everything that can become true about a TunnelTask, published once, at
    the moment it does.

    Publishers, not signals: a caller states the fact and walks away, and
    whoever cares (Slack mirroring, the activity feed, the routing flow)
    subscribes on the bus. That is what lets `tasks` stay an entity app with
    no idea `chats` or `channels` exist.
    """

    @staticmethod
    def created(task, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.TASK_CREATED, task.org,
            summary=f'{task.ref} created — {task.title}',
            actor=actor or task.requester, task=task, chat=task.chat,
            ref=task.ref, title=task.title,
        ))

    @staticmethod
    def updated(task, actor=None, **changes):
        return EventBus.publish(Envelope.of(
            EventType.TASK_UPDATED, task.org,
            summary=f'{task.ref} updated',
            actor=actor, task=task, chat=task.chat, **changes,
        ))

    @staticmethod
    def amended(task, text: str, actor=None):
        """The requester added to a request that has nowhere to put it.

        Every ticket has a conversation from birth now, so this is the rare
        case: a ticket whose chat could not be reached at all. Published so a
        reply the platform could not file still wakes the flow.
        """
        return EventBus.publish(Envelope.of(
            EventType.TASK_UPDATED, task.org,
            summary=f'{task.ref} — the requester added more detail',
            actor=actor or task.requester, task=task,
            amended=True, text=text[:2000],
        ))

    @staticmethod
    def deleted(org, ref, task_id, actor=None):
        """Takes a snapshot rather than the row, because by the time this is
        sent the row is already gone — which is the point. A listener with
        cleanup of its own (a schedule, say) handed a row that still exists
        would faithfully re-create exactly what it was asked to remove.

        The id travels in the payload because the envelope's own `task` is
        already gone — the Event row outlives its subject (events.Event scopes
        are SET_NULL), so the payload is the only place the reference can
        survive.
        """
        return EventBus.publish(Envelope.of(
            EventType.TASK_DELETED, org,
            summary=f'{ref} deleted',
            actor=actor, ref=ref, task_id=task_id,
        ))

    @staticmethod
    def blocked(task, reason: str, actor=None):
        """The flow cannot take this any further, and the requester is told.

        Said in the ticket's own conversation too, by the flow — this is the
        fact, not the telling. Silence is indistinguishable from thinking to
        the person who asked.
        """
        return EventBus.publish(Envelope.of(
            EventType.TASK_BLOCKED, task.org,
            summary=f'{task.ref} is blocked — {reason}'[:500],
            actor=actor, task=task, chat=task.chat, reason=reason,
        ))

    @staticmethod
    def assigned(task, agent=None, group=None, actor=None):
        target = agent.name if agent is not None else (group.name if group is not None else 'nobody')
        return EventBus.publish(Envelope.of(
            EventType.TASK_ASSIGNED, task.org,
            summary=f'{task.ref} assigned to {target}',
            actor=actor, agent=agent, group=group, task=task, chat=task.chat,
        ))

    @staticmethod
    def status_changed(task, from_status, to_status, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.TASK_STATUS_CHANGED, task.org,
            summary=f'{task.ref} is now {task.get_status_display().lower()}',
            actor=actor, task=task, chat=task.chat,
            from_status=from_status, to_status=to_status,
        ))

    @staticmethod
    def scheduled(task, actor=None):
        """Sent whenever a ticket's repeat setting changes, including to
        "does not repeat" — the scheduler has to hear about a schedule being
        removed as much as one being set."""
        return EventBus.publish(Envelope.of(
            EventType.TASK_SCHEDULED, task.org,
            summary=f'{task.ref}: {task.schedule_label.lower()}',
            actor=actor, task=task,
            cron=task.cron_expression, timezone=task.schedule_timezone,
        ))
