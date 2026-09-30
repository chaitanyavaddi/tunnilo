"""What a crew run produced, and how it got there.

Three things live here because they are three views of one run: the answer
(`Reply`), the exchange behind it (`Transcript`), and the structured decision a
step asked for (`Decision`). `CrewRun` is what produces all three, and the only
place `engine:*` events are emitted — so a step never has to remember to
publish them.
"""
import ast
import json
import logging
import re

from engine.commands import FrameKind, run_crew
from events.commands import EventBus
from events.translators import FrameTranslator

logger = logging.getLogger(__name__)

# How much of one agent's step is worth keeping. Long enough to follow the
# reasoning, short enough that a dozen of them still read as a conversation.
THOUGHT_LIMIT = 700
DETAIL_LIMIT = 300

# CrewAI's own coworker tools. A delegation is the most interesting thing in a
# deliberation — one agent handing to another is the conversation — so it is
# written as a handoff rather than left as a tool call nobody reads.
HANDOFF_TOOLS = ('delegate_work_to_coworker', 'ask_question_to_coworker')


class Reply:
    """An agent's answer, with its own scaffolding taken off.

    A model that has been given delegation tools narrates using them: it
    prints the call it is about to make, announces who it is delegating to,
    quotes the coworker's output back, and only then answers. All of that is
    the deliberation — it already has a home, behind the thinking disclosure —
    and none of it is an answer to the person who asked. Left in, the last
    message in a thread is a transcript of the machinery with the answer
    buried at the bottom.

    Stripped here rather than only asked for in a prompt, because a prompt is
    a request and this is an invariant: nothing addressed to a requester ever
    contains a tool call.
    """

    # CrewAI's code-execution wrapper, and the bare fences a model reaches for
    # when it is describing a call rather than making one.
    TOOL_BLOCK = re.compile(
        r'<(execute_tool|tool_call|function_calls?)>.*?</\1>', re.DOTALL | re.IGNORECASE)
    # "Delegation to Research Specialist:" and the paragraph introducing it.
    NARRATION = re.compile(
        r'^\s*(delegation to|delegating to|handing (this |it )?(off )?to|i will now delegate|'
        r'i (will|am going to) delegate|next,? i will delegate)\b.*$',
        re.IGNORECASE | re.MULTILINE)
    # The ReAct furniture CrewAI's own prompts put in front of an answer.
    SCAFFOLD = re.compile(
        r'^\s*(thought|action(\s+input)?|observation|final answer)\s*:\s*',
        re.IGNORECASE | re.MULTILINE)
    # A coworker's raw output quoted back under its own heading.
    QUOTED_OUTPUT = re.compile(
        r'^\s*[\w \-]+ output\s*:\s*$', re.IGNORECASE | re.MULTILINE)
    BLANK_RUN = re.compile(r'\n{3,}')

    @staticmethod
    def clean(text: str) -> str:
        if not text:
            return ''
        for pattern in (Reply.TOOL_BLOCK, Reply.NARRATION,
                        Reply.QUOTED_OUTPUT, Reply.SCAFFOLD):
            text = pattern.sub('', text)
        return Reply.BLANK_RUN.sub('\n\n', text).strip()


class Transcript:
    """The exchange worth reading, as records a disclosure can draw."""

    @staticmethod
    def of(steps, reply: str) -> tuple:
        """Every step that is not the answer itself, in the order it happened.

        The agent that finishes the work reports its own output as a step, so
        the final answer would otherwise appear twice — once as reasoning and
        once as the reply. When a single agent did everything and delegated to
        nobody, there is no exchange at all, and an empty disclosure is better
        than one containing the answer again.
        """
        turns = [t for t in (Transcript.turn(f) for f in steps
                             if not Transcript._is_the_answer(f, reply)) if t]
        return tuple(Transcript._in_order(turns))

    @staticmethod
    def turn(frame) -> dict:
        """One step as a record: who spoke, what they said, who they handed to."""
        who = frame.label or 'An agent'
        meta = frame.meta or {}
        tool = meta.get('tool') or ''
        detail = str(meta.get('detail') or '')

        if tool in HANDOFF_TOOLS:
            coworker, asked = Transcript._handoff(detail)
            return {'speaker': who, 'said': asked, 'to': coworker, 'tool': ''}

        said = Reply.clean(frame.text or '')[:THOUGHT_LIMIT]
        if not said and not tool:
            return {}
        return {'speaker': who, 'said': said, 'to': '',
                'tool': f'{tool} — {detail[:DETAIL_LIMIT]}'.strip(' —') if tool else ''}

    @staticmethod
    def line(turn: dict) -> str:
        """One turn as text, for anywhere that cannot render the structured form."""
        who = turn.get('speaker') or 'An agent'
        if turn.get('to'):
            asked = turn.get('said') or ''
            return f'**{who}** → **{turn["to"]}**' + (f': {asked}' if asked else '')
        parts = [f'**{who}**']
        if turn.get('said'):
            parts.append(turn['said'])
        if turn.get('tool'):
            parts.append(f'_{turn["tool"]}_')
        return '\n'.join(parts)

    @staticmethod
    def as_text(turns) -> str:
        return '\n\n'.join(Transcript.line(t) for t in turns)

    @staticmethod
    def _in_order(turns):
        """Puts a handoff before the answer it produced.

        CrewAI completes a delegation only once the coworker has replied, so
        the reply is emitted first and the ask second — which reads backwards.
        Pairing them is enough to fix it: a handoff swaps with the turn
        directly before it when that turn is the coworker answering.
        """
        ordered = list(turns)
        for i in range(1, len(ordered)):
            ask, answer = ordered[i], ordered[i - 1]
            if ask.get('to') and not answer.get('to') and answer.get('speaker') == ask['to']:
                ordered[i - 1], ordered[i] = ask, answer
        return ordered

    @staticmethod
    def _is_the_answer(frame, reply: str) -> bool:
        said = (frame.text or '').strip()
        if not said or not reply:
            return not said and not (frame.meta or {}).get('tool')
        answer = reply.strip()
        return said == answer or answer in said or said in answer

    @staticmethod
    def _handoff(detail: str):
        """(coworker, what they were asked) out of CrewAI's tool arguments.

        The arguments arrive as a Python dict rendered with repr(), so the
        quotes are single and the values routinely contain apostrophes —
        swapping quotes and hoping it parses as JSON turns the whole handoff
        into an unreadable blob, which is what it did. literal_eval reads the
        form it is actually in.
        """
        args = Transcript._read_args(detail)
        coworker = str(args.get('coworker') or '').strip()
        asked = str(args.get('task') or args.get('question') or args.get('context') or '').strip()
        if coworker:
            return coworker, asked[:DETAIL_LIMIT]
        return (detail[:DETAIL_LIMIT] or 'a coworker'), ''

    # Last resort when the argument string will not parse — truncated by a
    # token limit, or repr'd with an unescaped quote. Reading the two keys
    # that matter out of it beats losing the handoff entirely.
    ARG_PATTERN = re.compile(
        r"""['"](coworker|task|question|context)['"]\s*:\s*['"](.*?)['"]\s*[,}]""", re.DOTALL)

    @staticmethod
    def _read_args(detail: str) -> dict:
        for read in (ast.literal_eval, json.loads):
            try:
                value = read(detail)
            except (ValueError, SyntaxError, TypeError):
                continue
            if isinstance(value, dict):
                return value
        return {key: value for key, value in Transcript.ARG_PATTERN.findall(detail or '')}


class Decision:
    """A JSON answer from an agent, parsed defensively.

    Models wrap JSON in prose, in fences, or in an apology. Every step that
    asks for a structured answer reads it through here rather than each
    inventing its own salvage.
    """

    @staticmethod
    def parse(reply: str) -> dict:
        if not reply:
            return {}
        match = re.search(r'\{.*\}', reply, re.DOTALL)
        if not match:
            return {}
        try:
            value = json.loads(match.group(0))
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}


class CrewOutcome:
    """What a crew run produced: the answer, and how it got there.

    `turns` is the exchange itself — one record per agent that spoke or handed
    work on — kept structured rather than flattened to prose so the thinking
    disclosure can show each speaker with their own face.

    `run` is the ChatRun that captured the explore rail for this kickoff, so
    the step that posts the reply can finish it against the message and the
    task chat can stream the same trail test chat shows.
    """

    def __init__(self, reply='', turns=(), error='', run=None):
        self.reply = Reply.clean(reply)
        self.turns = tuple(turns)
        self.error = error
        self.run = run

    def __bool__(self) -> bool:
        return bool(self.reply.strip())

    @property
    def deliberation(self) -> str:
        """The same exchange as plain text, for anywhere that cannot render
        the structured form."""
        return Transcript.as_text(self.turns)

    @property
    def payload(self) -> dict:
        return {'turns': list(self.turns)}


class CrewRun:
    """Runs a crew and turns what happens into events.

    Every step that kicks off agents goes through here, so `engine:*` events
    are emitted in exactly one place.

    It also keeps the deliberation — what each agent actually thought and who
    it handed to — which is the real conversation behind the answer. Asking
    the model to summarise its own reasoning gives a tidy paragraph that may
    bear no relation to what happened; this is the transcript.

    When a chat is attached, a ChatRun is opened at CREW_STARTED so the task
    pane can show a pending Exploring shell (same shape as test chat) and so
    thoughts/tools survive a reload on the final bubble.
    """

    def __init__(self, org, *, task=None, chat=None, actor=None, lead_agent=None):
        self._org = org
        self._task = task
        self._chat = chat
        self._actor = actor
        self._lead_agent = lead_agent
        self._translator = FrameTranslator(
            org, task=task, chat=chat, actor=actor)

    def execute(self, spec, description, expected_output='') -> CrewOutcome:
        from chats.models import ChatRun, ChatRunEvent
        from chats.services import ChatRunService

        reply, error, steps = '', '', []
        run = None
        seq = 0

        for frame in run_crew(spec, description, expected_output,
                              user=self._actor):
            if frame.kind == FrameKind.CREW_STARTED and self._chat is not None:
                run = self._open_run(spec)
                if run is not None:
                    self._translator.bind_run(run)

            envelope = self._translator.to_envelope(frame)
            if envelope is not None:
                EventBus.publish(envelope)

            if frame.kind == FrameKind.THOUGHT and run is not None:
                meta = frame.meta or {}
                tool = meta.get('tool') or ''
                detail = str(meta.get('detail') or '')
                said = (frame.text or '').strip()
                if tool:
                    seq += 1
                    ChatRunService.record_event(
                        run, ChatRunEvent.Kind.TOOL_CALL,
                        label=tool, text=detail, seq=seq)
                if said:
                    seq += 1
                    ChatRunService.record_event(
                        run, ChatRunEvent.Kind.THOUGHT,
                        label=frame.label or 'Thought', text=said, seq=seq)

            if frame.kind == FrameKind.THOUGHT:
                steps.append(frame)
            elif frame.kind == FrameKind.DONE:
                reply = frame.text
            elif frame.kind == FrameKind.ERROR:
                error = frame.text
                if run is not None:
                    ChatRunService.finish_run(
                        run, ChatRun.Status.FAILED, error=error or '')

        if error and not reply:
            logger.warning('Crew run produced no output: %s', error)
        return CrewOutcome(
            reply=reply, turns=Transcript.of(steps, reply),
            error=error, run=run)

    def _open_run(self, spec):
        """A ChatRun for this kickoff — needs a lead agent because the model
        requires one. Prefer an explicit lead, then the chat's agent, then
        the crew chair / first specialist."""
        from chats.models import ChatRun

        agent = (
            self._lead_agent
            or (self._chat.agent if self._chat is not None else None)
            or getattr(spec, 'manager_agent', None)
            or (spec.agents[0] if getattr(spec, 'agents', None) else None)
        )
        if agent is None or self._chat is None:
            return None
        return ChatRun.objects.create(
            org=self._org,
            agent=agent,
            chat=self._chat,
            started_by=self._actor,
            source=ChatRun.Source.APP,
            status=ChatRun.Status.RUNNING,
        )
