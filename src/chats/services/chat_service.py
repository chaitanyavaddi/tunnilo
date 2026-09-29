from django.db.models import Count, Max
from django.utils import timezone

from chats.events import ChatEvents
from chats.models import Chat, ChatMessage, ChatRunEvent
from core.conversation import MessageKind, MessageRole, Origin
from engine.commands import turn


class ChatService:
    """Queries and persistence for conversations. Nothing in here runs an
    agent — that's ChatRunner's job, so a page render never risks touching
    crewai.

    How much history reaches the model is not decided here: the engine budgets
    it by tokens and folds the overflow into a summary (engine.commands.
    build_context). This layer just stores what that produced.
    """

    # ── Making one ──────────────────────────────────────────────────

    @staticmethod
    def for_task(org, *, title='', created_by=None, agent=None) -> Chat:
        """A ticket's conversation. Created with the ticket, before anything
        has been routed, because a requester saying more is the commonest
        thing that happens next and it needs somewhere to land."""
        return Chat.objects.create(
            org=org, kind=Chat.Kind.TASK, agent=agent,
            created_by=created_by, title=title[:200],
        )

    @staticmethod
    def for_agent(org, agent, user, title='') -> Chat:
        """The bench an agent is tested on — one per person per agent.

        `get_or_create`, not `create`: this runs on every render of the agent
        page, so creating unconditionally handed back a brand-new empty chat
        each time and the transcript looked like it had been wiped. There is
        deliberately no history list to pick between — the bench is one
        conversation you clear when you want a fresh one.
        """
        mine = Chat.objects.filter(
            org=org, kind=Chat.Kind.DIRECT, agent=agent, created_by=user)

        # The one with something in it wins, then the newest. Ordering by
        # message count first is what keeps the real transcript when this
        # runs against benches the old create-every-render behaviour left
        # duplicated — picking "newest" alone would hand back the last empty
        # shell instead.
        keep = mine.annotate(turns=Count('messages')).order_by('-turns', '-updated_at').first()
        if keep is None:
            return Chat.objects.create(
                org=org, kind=Chat.Kind.DIRECT, agent=agent,
                created_by=user, title=title[:200],
            )

        mine.exclude(pk=keep.pk).filter(messages__isnull=True).delete()
        return keep

    @staticmethod
    def direct_chats(agent):
        """The agent workspace's own conversation list — test-bench chats
        only, never the transcript of a ticket."""
        return (Chat.objects.filter(agent=agent, kind=Chat.Kind.DIRECT)
                .order_by('-updated_at'))

    # ── Reading one ─────────────────────────────────────────────────

    @staticmethod
    def messages(chat, *, include_thinking=True):
        """One conversation's transcript, with each assistant turn carrying
        the tool calls the run that produced it made.

        Attached here rather than looked up in the template, because a
        template doing ORM work would be both a convention break and an N+1.
        """
        if chat is None:
            return []
        qs = chat.messages.select_related('agent', 'user')
        if not include_thinking:
            qs = qs.exclude(kind=MessageKind.THINKING)
        messages = list(qs)

        runs = {
            run.reply_message_id: run
            for run in chat.runs.exclude(reply_message=None).prefetch_related('events')
        }
        step_kinds = (ChatRunEvent.Kind.TOOL_CALL, ChatRunEvent.Kind.THOUGHT)
        for message in messages:
            run = runs.get(message.pk)
            # Unified timeline (tools + plan/thinking) ordered by seq so a
            # reload matches the live Amazon Q step rail.
            message.tool_calls = [
                event for event in run.events.all()
                if event.kind in step_kinds
            ] if run else []
            message.explore_thoughts = sum(
                1 for e in message.tool_calls if e.kind == ChatRunEvent.Kind.THOUGHT)
            message.explore_tools = sum(
                1 for e in message.tool_calls if e.kind == ChatRunEvent.Kind.TOOL_CALL)
        return messages

    @staticmethod
    def message(pk):
        """One message by id — what a live stream has to hand, since an event
        carries the id and not the row."""
        if not pk:
            return None
        return ChatMessage.objects.filter(pk=pk).select_related('agent', 'user', 'chat').first()

    @staticmethod
    def participants(chat):
        """Everyone who has spoken, once each, agents first — the avatar stack
        on a conversation's header."""
        agents, people = {}, {}
        for message in chat.messages.select_related('agent', 'user'):
            if message.agent_id:
                agents.setdefault(message.agent_id, message.agent)
            elif message.user_id:
                people.setdefault(message.user_id, message.user)
        return [*agents.values(), *people.values()]

    # ── Writing to one ──────────────────────────────────────────────

    @staticmethod
    def add_user_message(chat, content, *, user=None, origin=Origin.APP, task=None,
                         external_ref='', restated=False):
        """`external_ref` is the turn's id on the platform it arrived from.

        Also what makes this safe to call twice: Slack retries a webhook it
        thinks we missed, and a retry must not add the same sentence again.

        `restated` marks a turn that is being written down rather than said —
        the routing step copying the original ask into the conversation it has
        just opened. Whoever reacts to new input has to be able to tell the
        difference, or the flow answers the same request twice.
        """
        if external_ref:
            already = chat.messages.filter(external_ref=external_ref).first()
            if already is not None:
                return already

        message = ChatMessage.objects.create(
            chat=chat, role=MessageRole.USER, content=content,
            user=user, origin=origin, external_ref=external_ref,
        )
        ChatService._after_write(chat, message, task=task, actor=user, restated=restated)
        return message

    @staticmethod
    def add_assistant_message(chat, content, *, agent=None, is_error=False,
                              kind=MessageKind.MESSAGE, task=None,
                              origin=Origin.APP, payload=None):
        """`agent` only needs setting when it differs from chat.agent — e.g.
        the task manager's own message in a conversation whose chat.agent is
        the agent it went on to assign. `kind=THINKING` marks internal
        deliberation: it stays in the transcript behind a disclosure but never
        reaches the model as history, and never leaves the platform."""
        message = ChatMessage.objects.create(
            chat=chat, role=MessageRole.ASSISTANT, content=content,
            agent=agent, is_error=is_error, kind=kind, origin=origin,
            payload=payload or {},
        )
        ChatService._after_write(chat, message, task=task, agent=agent)
        return message

    @staticmethod
    def _after_write(chat, message, *, task=None, actor=None, agent=None,
                     restated=False):
        # The first turn also names the conversation, so it is recognisable in
        # a list without a separate titling round-trip.
        fields = ['last_message_at', 'updated_at']
        chat.last_message_at = message.created_at or timezone.now()
        if not chat.title:
            chat.title = message.preview
            fields.append('title')
        chat.save(update_fields=fields)
        ChatEvents.message_added(message, task=task, actor=actor, agent=agent,
                                 restated=restated)

    @staticmethod
    def history(chat, exclude_pk=None):
        """The conversation so far as engine Turns, oldest first.

        Three things are left out. Errors: a failed run isn't something the
        agent should treat as its own prior turn. Thinking: internal
        deliberation is not conversation. And a message attributed to an agent
        other than the chat's own — replayed as a plain 'assistant' turn it
        reads as something *it* said, and continues a conversation with a
        colleague it thinks is itself.

        Unbounded on purpose: the engine decides what fits and summarises the
        rest, so trimming here would just hide turns from the thing that knows
        how to compress them.
        """
        chat_agent_id = chat.agent_id
        messages = chat.messages.exclude(is_error=True).exclude(kind=MessageKind.THINKING)
        if exclude_pk:
            messages = messages.exclude(pk=exclude_pk)
        return [
            turn(m.role, m.content) for m in messages
            if chat_agent_id is None or m.agent_id is None or m.agent_id == chat_agent_id
        ]

    @staticmethod
    def assign(chat, agent):
        """Whoever is answering now. Kept on the row rather than read through
        the task every time, because ChatRunner is handed a chat and has to
        know who it is running as."""
        if chat is None or chat.agent_id == getattr(agent, 'pk', None):
            return chat
        chat.agent = agent
        chat.save(update_fields=['agent', 'updated_at'])
        return chat

    @staticmethod
    def save_summary(chat, summary, covers):
        Chat.objects.filter(pk=chat.pk).update(
            context_summary=summary, context_summary_turns=covers,
        )
        chat.context_summary = summary
        chat.context_summary_turns = covers

    @staticmethod
    def stats(chat):
        return chat.messages.aggregate(count=Count('pk'), latest=Max('created_at'))
