from functools import partial

from django.db import transaction
from django_q.tasks import async_task

from core.conversation import MessageKind, MessageRole
from events.commands import Subscriber
from orchestration.queues import queue_for_task
from tasks.models import TunnelTask


class TaskIntakeSubscriber(Subscriber):
    """A new request wakes the flow up.

    Enqueued rather than run inline: Slack expects an ack within about three
    seconds, which is far less than a crew kickoff takes, and `on_commit`
    means the worker never picks up a row the request then rolls back.
    """

    def handle(self, envelope):
        if not envelope.task_id:
            return
        transaction.on_commit(
            partial(async_task, 'orchestration.tasks.advance_task', task_id=envelope.task_id,
                    cluster=queue_for_task(envelope.task_id)))


class InboundMessageSubscriber(Subscriber):
    """Hands an understood platform message to a worker.

    Enqueued rather than run inline for the same reason a new ticket is: what
    happens next is a crew kickoff, and the worker that published this is
    already holding a queue slot.
    """

    def handle(self, envelope):
        async_task('orchestration.tasks.receive_inbound', message=envelope.payload)


class AmendedRequestSubscriber(Subscriber):
    """A reply that could not be a message still moves the request on.

    The mirror of ChatReplySubscriber, for the one case that has no
    conversation to reply in. Whatever the requester said next has to reach
    the flow, or the invitation to say more was a lie.

    Gated on `amended` rather than on the event type, because
    `tasks:task_updated` is the general "this ticket changed" fact and
    advancing on all of them would put the flow in a loop with its own
    bookkeeping.
    """

    def handle(self, envelope):
        if not envelope.payload.get('amended') or not envelope.task_id:
            return
        transaction.on_commit(
            partial(async_task, 'orchestration.tasks.advance_task', task_id=envelope.task_id,
                    cluster=queue_for_task(envelope.task_id)))


class ChatReplySubscriber(Subscriber):
    """A human answering in a request's conversation moves the request on.

    Only new human turns count. An agent's own reply publishes the same event,
    and reacting to that would put the flow in a loop with itself.

    `restated` is the subtler case: a turn written down rather than said. It
    is the requester's words but not the requester speaking, and treating it
    as a reply queued a second advance against a ticket already being
    advanced — two identical questions to the requester, or two identical
    failures.
    """

    def handle(self, envelope):
        payload = envelope.payload
        if payload.get('role') != MessageRole.USER or payload.get('kind') == MessageKind.THINKING:
            return
        if payload.get('restated'):
            return
        task_id = envelope.task_id or self._task_for(envelope.chat_id)
        if task_id is None:
            return
        transaction.on_commit(
            partial(async_task, 'orchestration.tasks.advance_task', task_id=task_id,
                    cluster=queue_for_task(task_id)))

    def _task_for(self, chat_id):
        if not chat_id:
            return None
        return (TunnelTask.objects.filter(chat_id=chat_id)
                .values_list('pk', flat=True).first())
