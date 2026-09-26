from django_q.tasks import async_task

from channels.usecases import UseCase
from core.conversation import MessageKind, MessageRole, Origin
from events.commands import EventType, Subscriber


class TaskAnnouncementSubscriber(Subscriber):
    """Mirrors a ticket's lifecycle back to wherever it came from.

    Replaces the old `tasks.events` signal receivers: the fact is published
    once by whoever changed the task, and this decides what — if anything — a
    connected platform should hear about it. The posting itself is enqueued;
    see channels.tasks for why.
    """

    def handle(self, envelope):
        if not envelope.task_id:
            return
        if envelope.type == EventType.TASK_CREATED:
            _enqueue(UseCase.TASK_CREATED, envelope.org_id, envelope.task_id)
            return
        if envelope.type == EventType.TASK_BLOCKED:
            # Said even when the ticket has no thread — a request that could
            # not be routed has no channel of its own, and that is precisely
            # when its requester is sitting in Slack waiting.
            _enqueue(UseCase.TASK_BLOCKED, envelope.org_id, envelope.task_id,
                     text=envelope.payload.get('reason', ''))
        # A move to need-human used to be announced too. It never carried
        # anything: the thing needing a human is always said properly in the
        # very next message — the agent's own question, or the blocked reason
        # above — so it only ever arrived as a raised hand in front of the
        # real one.


class TaskConversationSubscriber(Subscriber):
    """Mirrors a ticket's conversation back out.

    Three things never leave the platform: internal deliberation between the
    managers and their group, a reply that arrived *from* the same channel we
    would be posting into (it is already sitting in that thread), and anything
    with no ticket behind it.
    """

    def handle(self, envelope):
        if not envelope.task_id:
            return
        payload = envelope.payload
        if payload.get('kind') == MessageKind.THINKING:
            return
        if payload.get('role') == MessageRole.USER and payload.get('source') != Origin.APP:
            return

        _enqueue(UseCase.TASK_MESSAGE, envelope.org_id, envelope.task_id,
                 text=payload.get('content', ''), agent_id=envelope.agent_id)


def _enqueue(use_case, org_id, task_id, text='', agent_id=None):
    async_task('channels.tasks.notify_task', org_id=org_id, use_case=use_case,
               task_id=task_id, text=text, agent_id=agent_id)
