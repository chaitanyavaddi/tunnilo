"""Run one chat turn: persist it, and relay the engine's Frames.

The division of labour is the point. This module owns *storage* — the user's
message, the ChatRun record, tool-call events, the assistant's reply, and the
guarantee that a run never stays RUNNING. `engine.commands` owns *execution*
and knows nothing about our models. Neither knows CrewAI exists except the one
adapter behind the engine.

So the frames this yields are the engine's frames, passed through with a run
attached. Swapping the engine's adapter — or the engine — changes nothing here.

## Memory

Nothing is cached between turns. The engine builds a fresh agent per run from
the DB row, inlining each Skill as SKILL.md text, so a turn holds its prompt
and its reply and then drops both. The reply is accumulated in one list and
persisted once; individual deltas are never written to the database.
"""
import logging
from dataclasses import dataclass

from chats.models import Chat, ChatMessage, ChatRun, ChatRunEvent
from chats.services.chat_service import ChatService
from chats.services.run_service import ChatRunService
from chats.services.turn_tools import TurnToolRegistry
from core.conversation import MessageRole, Origin
from engine.commands import FrameKind, build_context, converse, memory_scope_for

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SendChatMessage:
    """Command: a user's new message, to be answered by the chat's agent."""
    chat: Chat
    text: str
    user: object
    origin: str = Origin.APP


@dataclass(frozen=True)
class ResumeChatTurn:
    """Command: run the agent against a conversation's already-recorded
    opening message — a ticket's chat, whose first turn the routing step
    wrote before the assigned agent ever runs."""
    chat: Chat
    user: object


class ChatRunner:
    @staticmethod
    def stream(command: SendChatMessage):
        """Yield engine Frames for one turn, with `run` attached to each.

        Persists the user's message and a ChatRun before yielding anything, so
        the turn exists in the database even if the client disconnects one
        frame later.

        A run never stays RUNNING. If the consumer walks away mid-stream — the
        user closed the tab, or htmx tore the connection down — Python throws
        GeneratorExit in here, and the outer `finally` settles the run as
        CANCELLED. Without that, every abandoned stream left a row that the
        Logs tab shows as forever-running and the invocation count ignores.
        """
        chat, user = command.chat, command.user
        agent = chat.agent
        prompt_message = ChatService.add_user_message(
            chat, command.text, user=user, origin=command.origin,
            task=_task_of(chat))
        if agent is None:
            # Nobody is assigned yet — the flow picks that up off the message
            # event instead.
            return

        run = _Run(ChatRunService.start_run(chat, user, prompt_message))
        try:
            yield from ChatRunner._relay(chat, agent, command.text, run,
                                         prompt_message, user=user)
        finally:
            if not run.settled:
                ChatRunService.finish_run(run.row, ChatRun.Status.CANCELLED)

    @staticmethod
    def resume(command: ResumeChatTurn):
        """Like stream(), but the opening user message already exists.
        Reuses that message as the prompt instead of creating a second one,
        and its frame carries no message to render — that bubble is already
        on the page from the initial load."""
        chat, user = command.chat, command.user
        agent = chat.agent
        if agent is None:
            return
        prompt_message = (chat.messages.filter(role=MessageRole.USER)
                          .order_by('-created_at').first())
        if prompt_message is None:
            return

        run = _Run(ChatRunService.start_run(chat, user, prompt_message))
        try:
            yield from ChatRunner._relay(chat, agent, prompt_message.content, run,
                                         prompt_message, echo_prompt=False, user=user)
        finally:
            if not run.settled:
                ChatRunService.finish_run(run.row, ChatRun.Status.CANCELLED)

    @staticmethod
    def _relay(chat, agent, user_text, run, prompt_message, echo_prompt=True,
               user=None):
        task = _task_of(chat)

        # `start` is ours, not the engine's: it carries the persisted user
        # message so the caller can render the turn's opening immediately —
        # unless it's already on the page (resume()), in which case there's
        # nothing new to echo, only the pending shell below it.
        yield _attach(Frame(kind='start', message=prompt_message if echo_prompt else None), run)

        # Budget and summarise before running. The summary is persisted so the
        # next turn reuses it instead of paying for it again — and so the
        # prompt's prefix stays stable between turns.
        #
        # The memory scope is per (org, agent, user) — see engine.memory for
        # why per-user rather than per-agent. It's None when the agent has
        # memory off, which switches recall and writes off with it.
        context = build_context(
            agent,
            ChatService.history(chat, exclude_pk=prompt_message.pk),
            user_text,
            summary=chat.context_summary,
            summary_covers=chat.context_summary_turns,
            memory_scope=memory_scope_for(chat.org_id, chat.agent_id,
                                          run.row.started_by_id),
            chat_id=chat.pk,
        )
        if context.summary_changed:
            ChatService.save_summary(chat, context.summary, context.summary_covers)
            ChatRunService.record_event(
                run.row, ChatRunEvent.Kind.STATUS,
                label='history summarised',
                text=f'{context.folded} earlier turns folded into the summary',
                seq=0,
            )
        if context.recalled:
            ChatRunService.record_event(
                run.row, ChatRunEvent.Kind.STATUS,
                label='memory recalled',
                text='\n'.join(context.recalled)[:2000],
                seq=0,
            )

        parts = []
        seq = 0
        # `user` reaches the engine for one reason: a Composio app connected in
        # personal mode runs as the requester's own account.
        for frame in converse(agent, context, user=user,
                              extra_tools=TurnToolRegistry.build(chat, agent)):
            # Clear-chat may have deleted this run while CrewAI is still
            # working — stop yielding; finally settles (no-op if gone).
            if not ChatRun.objects.filter(pk=run.row.pk).exists():
                run.settled = True
                return

            if frame.kind == FrameKind.TOOL:
                seq += 1
                ChatRunService.record_event(
                    run.row, ChatRunEvent.Kind.TOOL_CALL,
                    label=(frame.tool.name if frame.tool else frame.label)[:200],
                    text=(frame.tool.arguments if frame.tool else '')[:2000],
                    seq=seq,
                )
                yield _attach(frame, run)

            elif frame.kind == FrameKind.THOUGHT:
                meta = frame.meta or {}
                # Tool results enrich the open TOOL_CALL row rather than
                # adding a second step with the same label.
                if meta.get('tool_result'):
                    _merge_tool_result(run.row, frame.label, frame.text)
                    yield _attach(frame, run)
                    continue
                # Thinking appends coalesce into one event so reload shows a
                # single "Thinking" step, not one row per token chunk.
                if (meta.get('stream') == 'append'
                        and _append_thought(run.row, frame.label, frame.text)):
                    yield _attach(frame, run)
                    continue
                seq += 1
                ChatRunService.record_event(
                    run.row, ChatRunEvent.Kind.THOUGHT,
                    label=(frame.label or 'Thought')[:200],
                    text=(frame.text or '')[:2000],
                    seq=seq,
                )
                yield _attach(frame, run)

            elif frame.kind == FrameKind.HEARTBEAT:
                yield _attach(frame, run)

            elif frame.kind == FrameKind.TEXT:
                parts.append(frame.text)
                yield _attach(frame, run)

            elif frame.kind == FrameKind.ERROR:
                seq += 1
                ChatRunService.record_event(
                    run.row, ChatRunEvent.Kind.ERROR,
                    label=frame.label[:200], text=frame.text[:2000], seq=seq,
                )
                message = ChatService.add_assistant_message(
                    chat, frame.text, agent=agent, is_error=True, task=task)
                run.settle(ChatRun.Status.FAILED, reply_message=message, error=frame.text)
                yield _attach(Frame(kind=FrameKind.ERROR, text=frame.text,
                                    message=message), run)
                return

            elif frame.kind == FrameKind.DONE:
                reply = frame.text or ''.join(parts).strip()
                message = ChatService.add_assistant_message(
                    chat, reply, agent=agent, task=task)
                run.settle(ChatRun.Status.SUCCEEDED, reply_message=message)
                yield _attach(Frame(kind=FrameKind.DONE, text=reply,
                                    message=message), run)
                return

            else:
                yield _attach(frame, run)


class Frame:
    """The engine's Frame plus what this layer adds: the persisted message and
    the run it belongs to. A thin local type rather than mutating the engine's
    frozen vocabulary from outside it."""
    __slots__ = ('kind', 'text', 'label', 'tool', 'meta', 'message', 'run')

    def __init__(self, kind, text='', label='', tool=None, meta=None,
                 message=None, run=None):
        self.kind = kind
        self.text = text
        self.label = label
        self.tool = tool
        self.meta = meta or {}
        self.message = message
        self.run = run


def _task_of(chat):
    """The ticket this conversation is about, if any — a reverse one-to-one
    that is absent far more often than not."""
    return getattr(chat, 'task', None)


def _merge_tool_result(run, tool_name, output):
    """Append tool output onto the latest matching TOOL_CALL event text."""
    if not output:
        return
    event = (run.events.filter(kind=ChatRunEvent.Kind.TOOL_CALL, label=tool_name)
             .order_by('-seq', '-pk').first())
    if event is None:
        event = (run.events.filter(kind=ChatRunEvent.Kind.TOOL_CALL)
                 .order_by('-seq', '-pk').first())
    if event is None:
        return
    prior = (event.text or '').rstrip()
    merged = f'{prior}\n\n→ {output}'.strip() if prior else output
    # QuerySet.update avoids Django 6 ObjectNotUpdated from save(update_fields=)
    # when the row races with a cancelled-run cleanup.
    ChatRunEvent.objects.filter(pk=event.pk).update(text=merged[:2000])


def _append_thought(run, label, chunk):
    """Append a thinking delta onto the latest matching THOUGHT event.

    Returns True when an existing row was updated (caller should not create
    another). False means nothing to append onto — create a fresh event.
    """
    if not chunk:
        return True
    event = (run.events.filter(kind=ChatRunEvent.Kind.THOUGHT, label=label)
             .order_by('-seq', '-pk').first())
    if event is None:
        return False
    new_text = ((event.text or '') + chunk)[:2000]
    updated = ChatRunEvent.objects.filter(pk=event.pk).update(text=new_text)
    return bool(updated)


def _attach(frame, run):
    """Re-wrap an engine Frame (or one of ours) with the run attached."""
    return Frame(
        kind=frame.kind,
        text=getattr(frame, 'text', ''),
        label=getattr(frame, 'label', ''),
        tool=getattr(frame, 'tool', None),
        meta=getattr(frame, 'meta', None),
        message=getattr(frame, 'message', None),
        run=run.row,
    )


class _Run:
    """The run row plus whether it has reached a terminal status.

    A plain local flag wouldn't survive: the terminal transition happens
    inside _relay, and the `finally` that needs to read it lives in stream().
    Wrapping both together is what lets the two share it.
    """
    __slots__ = ('row', 'settled')

    def __init__(self, row):
        self.row = row
        self.settled = False

    def settle(self, status, reply_message=None, error=''):
        ChatRunService.finish_run(self.row, status,
                                  reply_message=reply_message, error=error)
        self.settled = True
