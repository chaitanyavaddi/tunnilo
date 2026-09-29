"""Conversation: what was said, and where.

One surface, two reasons for it to exist. A task's chat is the conversation
about that piece of work — the Slack thread it came from, the agent's replies,
the requester's follow-ups. An agent's chat is the bench you test it on.

There is no group channel and no thread tree any more. A channel was a
conversation about nothing in particular, which is what made it need threads
to be readable; a task already is the subject, so its chat is one transcript.
"""
from django.conf import settings
from django.db import models

from core.conversation import MessageKind, MessageRole, Origin
from core.models import BaseModel


class Chat(BaseModel):
    """A conversation surface — a task's, or a 1:1 with one agent."""

    class Kind(models.TextChoices):
        TASK   = 'task',   'Task'
        DIRECT = 'direct', 'Direct'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='chats')
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.TASK)

    # Whoever is answering. On a task chat this follows the assignment, so a
    # ticket routed to an agent and the transcript of it agree; on a group's
    # task it stays null and every reply names its own speaker.
    agent = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL, null=True, blank=True, related_name='chats')

    # Null for a chat born from a channel event with no resolvable requester
    # (an unregistered Slack user, say) — see orchestration.intake.
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='chats')
    title      = models.CharField(max_length=200, blank=True, default='')

    # Running digest of turns too old to send verbatim, plus how many leading
    # turns it accounts for. Stored rather than recomputed because building it
    # costs an LLM call, and because a summary that changed every turn would
    # change the prompt's prefix every turn — which is exactly what stops a
    # provider from serving the bulk of the prompt from its cache.
    context_summary       = models.TextField(blank=True, default='')
    context_summary_turns = models.IntegerField(default=0)

    last_message_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['agent', '-updated_at'], name='chat_agent_recent_idx'),
            models.Index(fields=['org', 'kind', '-updated_at'], name='chat_org_kind_idx'),
        ]

    def __str__(self):
        return self.title or f'Chat #{self.pk}'

    @property
    def display_title(self):
        """Falls back to the opening user message so an untitled chat is
        still recognisable in a list."""
        if self.title:
            return self.title
        first = self.messages.filter(role=MessageRole.USER).first()
        return first.preview if first else 'New chat'


class ChatMessage(models.Model):
    Role   = MessageRole
    Kind   = MessageKind
    Origin = Origin

    chat       = models.ForeignKey(Chat, on_delete=models.CASCADE, related_name='messages')
    role       = models.CharField(max_length=20, choices=MessageRole.choices)
    kind       = models.CharField(max_length=20, choices=MessageKind.choices, default=MessageKind.MESSAGE)
    content    = models.TextField()
    # Who actually said this turn. `agent` null means "chat.agent, as usual";
    # `user` is set when a human said it, which is what lets one transcript
    # show several speakers without guessing from the role alone.
    agent      = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL, null=True, blank=True, related_name='chat_messages')
    user       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='chat_messages')
    origin     = models.CharField(max_length=20, choices=Origin.choices, default=Origin.APP)
    # The message's own id on the platform it was mirrored to (a Slack `ts`),
    # so an edit or a reaction arriving later can find the turn it belongs to
    # instead of guessing by content. Also what makes an inbound write
    # idempotent when Slack retries a webhook it thinks we missed.
    external_ref = models.CharField(max_length=100, blank=True, default='')
    # Structured detail for a turn that is more than prose. A THINKING message
    # keeps the deliberation here as `turns` — who said what, and who they
    # handed to — so the disclosure can render it as a conversation with faces
    # rather than as one paragraph nobody reads.
    payload    = models.JSONField(default=dict, blank=True)
    # A failed run is still recorded as an assistant turn so the transcript
    # keeps its shape and the user can see what went wrong inline.
    is_error   = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'pk']
        indexes = [
            models.Index(fields=['chat', 'created_at'], name='message_chat_idx'),
        ]

    def __str__(self):
        return f'{self.role}: {self.content[:40]}'

    @property
    def is_thinking(self):
        return self.kind == MessageKind.THINKING

    @property
    def turns(self):
        """The deliberation behind a THINKING message, oldest first."""
        return (self.payload or {}).get('turns', [])

    @property
    def speaker(self):
        """Whoever said it, as a name — an agent, a person, or the agent the
        chat belongs to."""
        if self.agent_id:
            return self.agent.name
        if self.user_id:
            return self.user.display_name
        if self.chat.agent_id and self.role == MessageRole.ASSISTANT:
            return self.chat.agent.name
        return 'You'

    @property
    def preview(self):
        """First 48 characters, ellipsised — the short display form used
        wherever this message stands in for a whole conversation."""
        return (self.content[:48] + '…') if len(self.content) > 48 else self.content


class ChatRun(models.Model):
    """One turn's agent execution — a *session*, in the product's words, and
    the row the agent's Activity tab lists.

    Separate from ChatMessage because a turn is not a message: it has a
    duration, a status, tool calls and a possible failure, none of which
    belong on the transcript row.
    """

    class Source(models.TextChoices):
        """Where the session came from. The Activity tab filters on it, and
        the three are genuinely different things to look at: a Slack thread is
        real work, a test chat is the owner trying something, and a routine
        step ran without anybody asking."""
        SLACK   = 'slack',   'Slack'
        ROUTINE = 'routine', 'Routine'
        TEST    = 'test',    'Test chat'
        APP     = 'app',     'App'

    class Status(models.TextChoices):
        RUNNING   = 'running',   'Running'
        SUCCEEDED = 'succeeded', 'Succeeded'
        FAILED    = 'failed',    'Failed'
        CANCELLED = 'cancelled', 'Cancelled'

    org    = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='chat_runs')
    agent  = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, related_name='runs')
    chat   = models.ForeignKey(Chat, on_delete=models.CASCADE, related_name='runs')
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='started_chat_runs')

    # Which operation answered. Null for a run that never picked one — a
    # routing decision, say — and that is a real state the Activity tab
    # shows as "—" rather than hiding the row.
    operation = models.ForeignKey('agents.Operation', on_delete=models.SET_NULL,
                                  null=True, blank=True, related_name='runs')
    source    = models.CharField(max_length=20, choices=Source.choices, default=Source.APP)

    prompt_message = models.ForeignKey(ChatMessage, on_delete=models.SET_NULL, null=True, blank=True, related_name='prompt_runs')
    reply_message  = models.ForeignKey(ChatMessage, on_delete=models.SET_NULL, null=True, blank=True, related_name='reply_runs')

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    error  = models.TextField(blank=True, default='')

    started_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    duration_ms = models.IntegerField(null=True, blank=True)

    # Denormalised so the Logs list doesn't need a COUNT per row.
    event_count = models.IntegerField(default=0)

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['agent', '-started_at'], name='chatrun_agent_recent_idx'),
            models.Index(fields=['agent', 'source', '-started_at'], name='chatrun_source_idx'),
        ]

    def __str__(self):
        return f'Run #{self.pk} ({self.status})'

    @property
    def duration_label(self):
        if self.duration_ms is None:
            return '—'
        if self.duration_ms < 1000:
            return f'{self.duration_ms}ms'
        return f'{self.duration_ms / 1000:.1f}s'


class ChatRunEvent(models.Model):
    """A notable moment inside a run — a tool call, a status change, a failure.

    Deliberately NOT one row per text delta: a reply is hundreds of deltas and
    persisting each would turn every turn into hundreds of inserts for data
    nobody reads back.
    """

    class Kind(models.TextChoices):
        STATUS    = 'status',    'Status'
        TOOL_CALL = 'tool_call', 'Tool call'
        THOUGHT   = 'thought',   'Thought'
        ERROR     = 'error',     'Error'

    run   = models.ForeignKey(ChatRun, on_delete=models.CASCADE, related_name='events')
    kind  = models.CharField(max_length=20, choices=Kind.choices)
    label = models.CharField(max_length=200, blank=True, default='')
    text  = models.TextField(blank=True, default='')
    seq   = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['seq', 'pk']

    def __str__(self):
        return f'{self.kind}: {self.label or self.text[:40]}'
