from django.contrib.auth import get_user_model

from chats.services import ChatService
from orgs.models import OrgMember
from tasks.events import TaskEvents
from tasks.models import TunnelTask
from tasks.schedule import CronExpression
from teams.models import TeamMember


class TunnelTaskService:
    """Persistence and lifecycle for a ticket.

    Deliberately knows nothing about crews: it records what a ticket is and
    publishes the fact that it changed. Whoever needs to react — the flow,
    Slack, the activity feed — subscribes.

    It does know about the conversation, because a ticket without one is a
    request nobody can answer. The chat is created with the ticket and lives
    and dies with it.
    """

    @staticmethod
    def _assign_ref(task):
        if not task.ref:
            task.ref = f'TUN{task.pk:03d}'
            task.save(update_fields=['ref'])

    @staticmethod
    def get_board(org, date_from=None, member_ids=None, agent_ids=None, team=None):
        """The five status sections, in the fixed order DECISIONS section 7
        gives them, each with its own items — the template just loops this, no
        per-status filtering there.

        Every ticket is on the board. There is no held-back phase any more:
        a request that has just arrived sits in In Queue, where it is visible
        and can be dragged, rather than in a waiting room nobody opens.
        """
        items = (TunnelTask.objects.filter(org=org)
                 .select_related('team', 'requester')
                 .prefetch_related('task_agents__agent'))
        if team is not None:
            items = items.filter(team=team)
        if date_from is not None:
            items = items.filter(created_at__gte=date_from)
        if member_ids is not None:
            items = items.filter(requester_id__in=member_ids)
        if agent_ids is not None:
            items = items.filter(agents__in=agent_ids).distinct()
        items = items.order_by('-created_at')

        by_status = {}
        for item in items:
            by_status.setdefault(item.status, []).append(item)
        return [(status, label, by_status.get(status, [])) for status, label in TunnelTask.Status.choices]

    @staticmethod
    def update_status(task, status, actor=None):
        from_status = task.status
        if from_status == status:
            return task
        task.status = status
        task.save(update_fields=['status', 'updated_at'])
        TaskEvents.status_changed(task, from_status, status, actor=actor)
        return task

    @staticmethod
    def assign(task, agents, *, notes=None, actor=None):
        """Put one or more agents on a task, replacing whoever was on it.

        The chat follows: one agent and the transcript is theirs, several and
        it keeps no single agent so every reply names its own speaker. That is
        the only honest way to show a handful of agents answering in one
        thread, and it is why `Chat.agent` is nullable.
        """
        from tasks.models import TaskAgent

        agents = [a for a in agents if a is not None]
        task.task_agents.all().delete()
        TaskAgent.objects.bulk_create([
            TaskAgent(task=task, agent=agent, order=order)
            for order, agent in enumerate(agents)
        ])

        if notes is not None:
            task.coordination_notes = notes
            task.save(update_fields=['coordination_notes', 'updated_at'])

        ChatService.assign(task.chat, agents[0] if len(agents) == 1 else None)
        TaskEvents.assigned(task, agents=agents, actor=actor)
        return task

    @staticmethod
    def route_to_agent(task, agent, actor=None):
        """One agent. Kept beside `assign` because most callers mean exactly
        this and a one-element list at every call site reads worse."""
        return TunnelTaskService.assign(task, [agent], actor=actor)

    @staticmethod
    def close(task, actor=None):
        return TunnelTaskService.update_status(task, TunnelTask.Status.SUCCESS, actor=actor)

    @staticmethod
    def reopen(task, actor=None):
        return TunnelTaskService.update_status(task, TunnelTask.Status.IN_PROGRESS, actor=actor)

    @staticmethod
    def set_schedule(task, data, actor=None):
        """Compiles the user's dropdown choice into cron, which is the only
        form the runner reads."""
        task.schedule_kind         = data.schedule_kind
        task.schedule_time         = data.schedule_time
        task.schedule_weekday      = data.schedule_weekday
        task.schedule_day_of_month = data.schedule_day_of_month
        task.schedule_timezone     = data.schedule_timezone or 'UTC'
        task.cron_expression       = str(CronExpression.from_schedule(
            data.schedule_kind, data.schedule_time, data.schedule_weekday,
            data.schedule_day_of_month, data.cron_expression,
        ))
        task.save(update_fields=[
            'schedule_kind', 'schedule_time', 'schedule_weekday',
            'schedule_day_of_month', 'schedule_timezone', 'cron_expression',
            'updated_at',
        ])
        # Published whether or not a schedule survives the change: turning
        # one off has to reach the scheduler just as much as turning one on.
        TaskEvents.scheduled(task, actor=actor)
        return task

    @staticmethod
    def resolve_requester(org, email: str):
        """Best-effort identity resolution: our own User by email, checked
        against org membership, then their team in this org. Either half can
        come back None — a ticket still gets created either way."""
        if not email:
            return None, None

        user = get_user_model().objects.filter(email__iexact=email).first()
        if user is None or not OrgMember.objects.filter(org=org, user=user).exists():
            return None, None

        membership = TeamMember.objects.filter(team__org=org, user=user).select_related('team').first()
        return user, (membership.team if membership else None)

    @staticmethod
    def thread_is_known(org, channel_id: str, thread_key: str) -> bool:
        """Whether a platform thread already belongs to a ticket.

        Deliberately an existence check and not find_by_thread_key: this is
        asked of every message in every channel the app can see, and almost
        every answer is no.
        """
        return TunnelTask.objects.filter(
            org=org, platform_channel_id=channel_id, source_thread_key=thread_key,
        ).exists()

    @staticmethod
    def find_by_thread_key(org, channel_id: str, thread_key: str):
        return TunnelTask.objects.filter(
            org=org, platform_channel_id=channel_id, source_thread_key=thread_key,
        ).select_related('chat', 'requester').prefetch_related(
            'task_agents__agent').first()

    @staticmethod
    def get_or_create_from_mention(org, message):
        """One ticket per (channel, thread) — every later mention in the same
        thread hits the same row via get_or_create's uniqueness, so it never
        creates a second ticket.

        `message` is a channels.inbound.InboundMessage. Read as attributes,
        not imported: a ticket has no business knowing what a channel is.
        """
        requester, team = TunnelTaskService.resolve_requester(org, message.sender_email)
        title = message.text[:300] or f'Mention in {message.channel_id}'
        task, created = TunnelTask.objects.get_or_create(
            org=org,
            platform_channel_id=message.channel_id,
            source_thread_key=message.thread_key,
            defaults={
                'source_channel_id': message.connection_id,
                'origin': message.origin,
                'team': team,
                'requester': requester,
                'requester_email': message.sender_email,
                'title': title,
                'raw_text': message.text,
            },
        )
        if created:
            TunnelTaskService._open_conversation(task, message.text, origin=message.origin,
                                                 external_ref=message.message_key)
            TunnelTaskService._assign_ref(task)
            TaskEvents.created(task)
        return task, created

    @staticmethod
    def set_brief(task, brief: str):
        """Task Manager's handoff for the specialists on this ticket.

        Does not touch `raw_text` — the requester's words stay the source of
        truth; the brief is orientation layered on top.
        """
        task.brief = (brief or '').strip()
        task.save(update_fields=['brief', 'updated_at'])
        return task

    @staticmethod
    def create_ticket(org, team, user, title, description, agents=(), notes=''):
        """A ticket opened straight from the board rather than born from a
        channel mention — same entity, same board, no source thread.

        `agents` empty means the requester did not pick anybody, which is what
        sends it to the task manager. Anything they did pick is final:
        RoutingStep does not second-guess a person.
        """
        task = TunnelTask.objects.create(
            org=org, team=team, title=title, raw_text=description,
            requester=user, requester_email=getattr(user, 'email', ''),
            coordination_notes=notes,
            status=TunnelTask.Status.IN_QUEUE,
        )
        TunnelTaskService._open_conversation(task, description or title)
        TunnelTaskService._assign_ref(task)
        if agents:
            TunnelTaskService.assign(task, agents, actor=user)
        TaskEvents.created(task, actor=user)
        return task

    @staticmethod
    def _open_conversation(task, text, *, origin=None, external_ref=''):
        """Every ticket gets its conversation at birth, opening with the ask
        itself.

        Before routing, not after: a requester who says more while the ticket
        is still being placed has somewhere for it to land, and the agent that
        eventually picks it up reads one transcript rather than a ticket body
        plus a conversation that started later.
        """
        chat = ChatService.for_task(
            task.org, title=task.title, created_by=task.requester, agent=None)
        task.chat = chat
        task.save(update_fields=['chat', 'updated_at'])
        if (text or '').strip():
            ChatService.add_user_message(
                chat, text, user=task.requester, origin=origin or task.origin,
                task=task, external_ref=external_ref)
        return chat

    @staticmethod
    def delete_task(task, actor=None):
        org, ref, task_id, chat = task.org, task.ref, task.pk, task.chat
        task.delete()
        if chat is not None:
            chat.delete()
        TaskEvents.deleted(org, ref, task_id, actor=actor)
