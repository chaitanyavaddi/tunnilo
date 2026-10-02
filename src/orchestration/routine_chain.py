"""React to settled routine-born tasks: store outcome, advance the chain."""
from events.commands import Subscriber
from tasks.models import TunnelTask


class RoutineChainSubscriber(Subscriber):
    """When a Work step's TunnelTask settles, persist the outcome and continue."""

    def handle(self, envelope):
        to_status = envelope.payload.get('to_status')
        if to_status not in (TunnelTask.Status.SUCCESS, TunnelTask.Status.FAILED):
            return
        task_id = envelope.task_id
        if not task_id:
            return
        task = (
            TunnelTask.objects
            .select_related('routine_run', 'routine_step', 'chat', 'team', 'org')
            .filter(pk=task_id)
            .first()
        )
        if task is None or task.routine_run_id is None:
            return

        if to_status == TunnelTask.Status.SUCCESS:
            _store_outcome(task)

        from routines.runner import RoutineRunner
        RoutineRunner.on_task_settled(task)


def _store_outcome(task: TunnelTask) -> None:
    """Write the final assistant reply to Bunny; fall back to brief/raw_text."""
    from chats.models import ChatMessage
    from core.conversation import MessageRole
    from tasks.artifacts import ArtifactStore, TaskArtifact

    if task.artifacts.filter(kind=TaskArtifact.Kind.OUTCOME).exists():
        return

    body = ''
    if task.chat_id:
        last = (
            ChatMessage.objects
            .filter(chat_id=task.chat_id, role=MessageRole.ASSISTANT, is_error=False)
            .order_by('-pk')
            .first()
        )
        if last is not None:
            body = last.content or ''
    if not body:
        body = (task.brief or task.raw_text or '').strip()
    if not body:
        return

    # Bunny may be unset in local/test — still keep a DB row with empty URL.
    try:
        ArtifactStore.put_task_outcome(task, body)
    except Exception:
        TaskArtifact.objects.create(
            org=task.org,
            task=task,
            team=task.team,
            kind=TaskArtifact.Kind.OUTCOME,
            storage_key='',
            url='',
            summary=body[:2000],
            content_type='text/markdown; charset=utf-8',
            size=len(body.encode('utf-8')),
            original_name='outcome.md',
        )
