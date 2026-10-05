"""django-q entry points.

Every one of these takes an id rather than a model: arguments are pickled onto
the broker's queue table, and a row that outlives the request has to be looked
up fresh anyway.
"""
from django_q.tasks import async_task

from channels.inbound import InboundMessage
from flows.commands import FlowClaim
from orchestration.intake import ChannelIntake
from orchestration.queues import queue_for_task
from orchestration.service import TaskFlowRunner
from tasks.models import TunnelTask


def advance_task(task_id: int):
    """Move a request as far along as it can go right now.

    Enqueued on creation, on every human reply, and by the routing step's own
    opening message — several of which land at once. The claim is what keeps
    that from becoming several crews answering the same question in parallel;
    whoever loses it leaves a note, and the holder goes round again for them.
    """
    task = _load(task_id)
    if not TaskFlowRunner.should_advance(task):
        return
    if not FlowClaim.take(task):
        return

    try:
        TaskFlowRunner.advance(task)
    finally:
        if FlowClaim.release(task):
            async_task('orchestration.tasks.advance_task', task_id=task_id,
                       cluster=queue_for_task(task_id))


def _load(task_id: int):
    return TunnelTask.objects.filter(pk=task_id).select_related(
        'org', 'chat', 'requester').prefetch_related('task_agents__agent').first()


def run_scheduled_task(task_id: int):
    """Re-run a scheduled request."""
    task = _load(task_id)
    if task is None:
        return
    if not FlowClaim.take(task):
        return
    try:
        TaskFlowRunner.advance(task)
    finally:
        FlowClaim.release(task)


def receive_inbound(message: dict):
    """Turn an understood inbound platform message into a request or a reply."""
    ChannelIntake.receive(InboundMessage.from_payload(message))
