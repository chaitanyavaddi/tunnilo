from django.db.models import Count, Max
from django.utils import timezone

from chats.models import Chat, ChatRun, ChatRunEvent

# Runs shown in the Logs tab. A hard cap rather than pagination for now —
# the tab is a recent-activity view, not an audit log.
RECENT_RUNS_LIMIT = 50


class ChatRunService:
    @staticmethod
    def start_run(chat, user, prompt_message):
        # A DIRECT chat is the agent's own test bench, so its runs are
        # TEST, not APP: trying something out is not work the agent did, and
        # counting it as such put every experiment in Recent runs beside real
        # tickets (item 4 feedback).
        # Routine-born tickets tag their chat runs so Logs can filter them.
        if chat.kind == Chat.Kind.DIRECT:
            source = ChatRun.Source.TEST
        elif getattr(getattr(chat, 'task', None), 'origin', None) == 'routine':
            source = ChatRun.Source.ROUTINE
        else:
            source = ChatRun.Source.APP
        return ChatRun.objects.create(
            org=chat.org,
            agent=chat.agent,
            chat=chat,
            started_by=user,
            prompt_message=prompt_message,
            source=source,
            status=ChatRun.Status.RUNNING,
        )

    @staticmethod
    def record_event(run, kind, label='', text='', seq=0):
        # Clear-chat deletes runs while an SSE stream may still be writing.
        # Skip quietly — the stream's finally will settle (or no-op) next.
        if not ChatRun.objects.filter(pk=run.pk).exists():
            return None
        ChatRunEvent.objects.create(run=run, kind=kind, label=label, text=text, seq=seq)
        ChatRun.objects.filter(pk=run.pk).update(event_count=run.event_count + 1)
        run.event_count += 1

    @staticmethod
    def finish_run(run, status, reply_message=None, error=''):
        now = timezone.now()
        duration_ms = int((now - run.started_at).total_seconds() * 1000)
        # QuerySet.update: Django 6 save(update_fields=) raises NotUpdated when
        # Clear deleted the row mid-stream. Zero rows means already gone — done.
        updated = ChatRun.objects.filter(pk=run.pk).update(
            status=status,
            error=error or '',
            reply_message=reply_message,
            finished_at=now,
            duration_ms=duration_ms,
            updated_at=now,
        )
        if updated:
            run.status = status
            run.error = error or ''
            run.reply_message = reply_message
            run.finished_at = now
            run.duration_ms = duration_ms
        return run

    @staticmethod
    def recent_runs(agent):
        return list(
            ChatRun.objects
            .filter(agent=agent)
            .select_related('chat')
            .order_by('-started_at')[:RECENT_RUNS_LIMIT]
        )

    @staticmethod
    def agent_meta(agent):
        """The profile strip's figures — one aggregate query for both.

        Only completed work counts as a task, so a failed or abandoned run
        doesn't inflate the number the card presents as output.
        """
        stats = ChatRun.objects.filter(
            agent=agent, status=ChatRun.Status.SUCCEEDED,
        ).aggregate(tasks=Count('pk'), last_worked=Max('finished_at'))

        return {
            'tasks': stats['tasks'] or 0,
            'last_worked': stats['last_worked'],
        }
