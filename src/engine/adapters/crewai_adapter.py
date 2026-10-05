"""The only module in the codebase that imports crewai.

Translates our Agent rows into CrewAI objects and CrewAI's stream back into
our Frames. Everything CrewAI-shaped stops here.

crewai imports are function-local throughout: it pulls a heavy dependency
tree, and nothing outside an actual run should pay for it — management
commands, migrations and page renders must stay fast.

Two behaviours worth knowing, both measured rather than assumed:

  * `Crew(stream=True)` alone does not stream. It opens the streaming channel,
    but a bare model string builds a non-streaming client, so the channel
    carries a single chunk holding the whole reply. `build_llm(streaming=True)`
    passing an explicit `LLM(stream=True)` is what makes the provider emit
    deltas at all.
  * How live those deltas are is the provider's call, not ours. Measured on
    gemini-2.5-flash: with thinking enabled the first chunk arrives at 3.35s
    of a 3.74s call (10% spread — reads as one blob); with thinking disabled,
    at 1.05s of 1.94s (46% spread — visibly incremental). The dead air is the
    model reasoning before it emits any output token. Confirmed identical when
    calling google-genai directly with crewai out of the path, so it is not
    something this adapter can fix.
"""
import logging
import re
from contextlib import contextmanager

from engine.frames import Frame, FrameKind, ToolCall

logger = logging.getLogger(__name__)

# Mirrors crewai.skills.models: name must be 1–64 chars of lowercase
# kebab-case, description 1–1024, compatibility ≤500. Our Skill.name is a
# free-text display name ("Writing Skill"), so it has to be transformed
# rather than passed through — and Django's slugify isn't enough, since it
# preserves underscores which this pattern rejects.
SKILL_NAME_RE      = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
MAX_SKILL_NAME_LEN = 64
MAX_SKILL_DESC_LEN = 1024
MAX_COMPAT_LEN     = 500


# ── Skills ───────────────────────────────────────────────────────────

def crewai_skill_name(skill) -> str:
    """A CrewAI-legal skill name derived from our display name.

    "Writing Skill" → "writing-skill". Everything non-alphanumeric becomes a
    hyphen (so underscores, punctuation and unicode are handled, unlike
    slugify), runs are collapsed, and the result is trimmed to 64 chars
    without leaving a trailing hyphen. Falls back to the primary key if
    nothing usable survives — a name is mandatory.
    """
    raw = (skill.slug or skill.name or '').lower()
    raw = re.sub(r'[^a-z0-9]+', '-', raw).strip('-')
    raw = re.sub(r'-{2,}', '-', raw)[:MAX_SKILL_NAME_LEN].strip('-')
    return raw if SKILL_NAME_RE.match(raw) else f'skill-{skill.pk}'


def _yaml_quote(value: str) -> str:
    """Double-quoted YAML scalar. Frontmatter is parsed as YAML, so an
    unquoted description containing ": " or "#" would corrupt it."""
    collapsed = ' '.join((value or '').split())
    escaped = collapsed.replace('\\', '\\\\').replace('"', '\\"')
    return f'"{escaped}"'


def operation_to_markdown(operation, body='') -> str:
    """One operation rendered as an inline SKILL.md document.

    CrewAI's `skills=` accepts inline SKILL.md strings (crewai >= 1.15.2), so
    a DB-backed operation can be handed over without ever touching the
    filesystem. Every field is normalised to CrewAI's limits here so a
    user-entered value can't fail validation mid-run.

    `body` is the instructions with their `{{tool:…}}` references already
    expanded — resolved by the caller, which has the org to resolve them
    against. Handing over the raw template would put literal braces in front
    of a model, which reads as a placeholder it is meant to fill.
    """
    skill = operation.skill
    name = crewai_skill_name(skill)
    description = ' '.join((operation.description or skill.description or '').split())[:MAX_SKILL_DESC_LEN]
    if not description:
        description = operation.name or name   # required, must be non-empty

    from agents.composio_guidance import append_to_body

    # Author text only in the editor; runtime tool guidance is appended here
    # so the model sees it and the human never has to.
    prompt_body = append_to_body(operation, body or skill.markdown_body or '')

    lines = ['---', f'name: {name}', f'description: {_yaml_quote(description)}']
    if skill.compatibility:
        lines.append(f'compatibility: {_yaml_quote(skill.compatibility[:MAX_COMPAT_LEN])}')
    lines += ['---', '', prompt_body]
    return '\n'.join(lines)


# ── Agent / LLM construction ─────────────────────────────────────────

def build_llm(agent, streaming=False):
    """The agent's LLM.

    Returns the plain model string when not streaming, so the non-streaming
    path keeps CrewAI's own default client construction. See the module
    docstring for why `streaming=True` has to build an explicit LLM.
    """
    model = agent.llm_model or 'openai/gpt-4o'
    if not streaming:
        return model

    from crewai import LLM

    kwargs = dict(model=model, stream=True)
    if agent.llm_temperature is not None:
        kwargs['temperature'] = agent.llm_temperature
    if agent.llm_max_tokens is not None:
        kwargs['max_tokens'] = agent.llm_max_tokens
    return LLM(**kwargs)


def build_agent(agent, streaming=False, allow_delegation=None, extra_tools=None,
                user=None):
    """Construct the CrewAI Agent for one of our Agent rows.

    Mapped today: role / goal / backstory / model / behaviour flags,
    Operations as inline SKILL.md, and the Tools those operations name.

    Tools come from engine.crewai_tools: catalogue rows whose slug it
    recognises, plus the Composio actions this agent's team is allowed. Rows it
    can't execute are dropped rather than passed through as bare names — an
    agent told it has a tool it cannot call will announce that it used the tool
    and invent the result. `extra_tools` are appended alongside those — built
    CrewAI tool instances from the caller, for capabilities that aren't a
    catalogue Tool row (e.g. tasks.tools.CloseTaskTool, scoped to one Task).

    `user` is who the run is for. It only matters for Composio apps connected
    in personal mode, where the agent acts with that person's own account and
    has nothing to act with if they have never connected.

    Knowledge is not put in the prompt. An agent with documents attached gets
    three tools to list, read and search them (knowledge.tools), so a library
    costs context only when a question needs it.

    `allow_delegation` defaults to the agent's own setting; the conversation
    strategy overrides it to False, since a single-agent chat has nobody to
    delegate to.

    """
    from crewai import Agent as CrewAgent

    # Inline SKILL.md strings: crewai's load_skills() promotes these to
    # INSTRUCTIONS disclosure, so the markdown body lands in the system
    # prompt (verified by inspecting the messages sent to the LLM) — no need
    # to hand-build Skill objects against crewai's internals.
    #
    # An agent's abilities are exactly its enabled operations. Nothing else
    # reaches the prompt as instruction, which is the whole point of the
    # change: what an agent does is a list you can read, not an open set.
    from agents.operations import OperationReferences, OperationService

    operations = OperationService.for_prompt(agent)
    skills = [
        operation_to_markdown(
            op, OperationReferences.render(agent.org, op.skill.markdown_body))
        for op in operations
    ]

    kwargs = dict(
        role=agent.role or agent.name,
        goal=agent.goal or f'Assist with anything related to {agent.name}.',
        backstory=agent.backstory or f'You are {agent.name}.',
        llm=build_llm(agent, streaming=streaming),
        verbose=agent.verbose,
        allow_delegation=(agent.allow_delegation if allow_delegation is None
                          else allow_delegation),
        cache=agent.cache_enabled,
        max_iter=agent.max_iter or 25,
        # CrewAI emits AgentReasoningCompletedEvent.plan when this is on —
        # that's the "why" trail chat streams into the step list.
        reasoning=bool(getattr(agent, 'reasoning', False)),
    )
    if agent.max_execution_time:
        kwargs['max_execution_time'] = agent.max_execution_time
    if agent.max_rpm:
        kwargs['max_rpm'] = agent.max_rpm
    if skills:
        kwargs['skills'] = skills

    from engine.crewai_tools import build_tools
    tools = build_tools(OperationService.tools_for(agent), agent=agent, user=user)
    from knowledge.tools import tools_for as knowledge_tools
    tools += knowledge_tools(agent)
    tools += list(extra_tools or [])
    if tools:
        kwargs['tools'] = tools

    return CrewAgent(**kwargs)


def build_task(description, expected_output, crew_agent=None):
    """`crew_agent` is None for a hierarchical crew, where the manager picks
    who does the work."""
    from crewai import Task

    kwargs = dict(description=description, expected_output=expected_output)
    if crew_agent is not None:
        kwargs['agent'] = crew_agent
    return Task(**kwargs)


def _temporary_handlers(registrations):
    """Register event-bus handlers and remove only those on exit.

    Must NOT use `crewai_event_bus.scoped_handlers()`: that helper clears
    *every* handler for the duration of the block — including CrewAI's own
    EventListener (~85 handlers for LLMStreamChunk, ToolUsage*, etc.). Those
    listeners feed `Crew(stream=True)` chunk streaming; stripping them mid-
    kickoff leaves the iterator hung after a tool call (chat looks stuck,
    run ends CANCELLED when the client gives up).
    """
    from contextlib import contextmanager
    from crewai.events import crewai_event_bus

    @contextmanager
    def _ctx():
        bound = []
        for event_type, handler in registrations:
            crewai_event_bus.on(event_type)(handler)
            bound.append((event_type, handler))
        try:
            yield
        finally:
            for event_type, handler in bound:
                crewai_event_bus.off(event_type, handler)

    return _ctx()


@contextmanager
def observe():
    """Collect what the agents actually do during a kickoff.

    Yields a list that fills with (who, said, tool, detail) as the run goes.

    CrewAI's `step_callback` is the documented hook for this and does not fire
    at all in 1.15 — measured, not assumed. Its event bus does, and carries
    more besides: a delegation arrives as a tool call naming the coworker and
    the question, which is the part worth reading.

    For live chat streaming, use `stream_bus_frames()` instead — this helper
    is the post-hoc path used by multi-agent crew runs.
    """
    from crewai.events.types.agent_events import AgentExecutionCompletedEvent
    from crewai.events.types.tool_usage_events import ToolUsageFinishedEvent

    steps = []

    def who(event):
        return (getattr(event, 'agent_role', None)
                or getattr(getattr(event, 'agent', None), 'role', '')
                or 'An agent')

    def _agent_done(source, event):
        steps.append((who(event), str(getattr(event, 'output', '') or ''), '', ''))

    def _tool_done(source, event):
        steps.append((who(event), '', getattr(event, 'tool_name', '') or '',
                      str(getattr(event, 'tool_args', '') or '')))

    with _temporary_handlers([
        (AgentExecutionCompletedEvent, _agent_done),
        (ToolUsageFinishedEvent, _tool_done),
    ]):
        yield steps


# Cap matches ChatRunEvent text truncation in ChatRunner.
_BUS_TEXT_CAP = 2000


class _BusFrameStream:
    """Queue of Frames filled by CrewAI event-bus handlers during kickoff.

    CrewAI may invoke sync handlers on a worker thread; SimpleQueue is
    thread-safe, and `drain()` between stream chunks picks them up.
    """

    __slots__ = ('_queue', '_thinking_open')

    def __init__(self):
        from queue import SimpleQueue
        self._queue = SimpleQueue()
        self._thinking_open = False

    def put(self, frame):
        self._queue.put(frame)

    def close_thinking(self):
        """Next thinking chunk opens a new step rather than appending."""
        self._thinking_open = False

    def drain(self):
        from queue import Empty
        while True:
            try:
                yield self._queue.get_nowait()
            except Empty:
                return


@contextmanager
def stream_bus_frames(emit=None):
    """Subscribe to CrewAI internals and yield a drainable Frame queue.

    Surfaces the why-trail into chat:
      * AgentReasoningCompletedEvent.plan → THOUGHT (label Plan)
      * LLMThinkingChunkEvent → THOUGHT (label Thinking; start then append)
      * ToolUsageFinishedEvent.output → THOUGHT with meta.tool_result
        (UI merges into the matching tool step; not a second rail entry)

    Handlers are additive — CrewAI's EventListener stays registered so
    `Crew(stream=True)` keeps receiving LLM/tool stream chunks.

    `emit`, when set, receives each Frame immediately (used by the threaded
    `run()` loop so thinking/tool-result can leave the adapter while kickoff
    is still blocked waiting on the next stream chunk).
    """
    from crewai.events.types.llm_events import LLMThinkingChunkEvent
    from crewai.events.types.reasoning_events import AgentReasoningCompletedEvent
    from crewai.events.types.tool_usage_events import ToolUsageFinishedEvent

    bus = _BusFrameStream()

    def _emit(frame):
        if emit is not None:
            emit(frame)
        else:
            bus.put(frame)

    def _plan(source, event):
        bus.close_thinking()
        plan = (getattr(event, 'plan', None) or '').strip()
        if plan:
            _emit(Frame(
                kind=FrameKind.THOUGHT,
                label='Plan',
                text=plan[:_BUS_TEXT_CAP],
            ))

    def _thinking(source, event):
        chunk = getattr(event, 'chunk', None) or ''
        if not chunk:
            return
        if not bus._thinking_open:
            bus._thinking_open = True
            _emit(Frame(
                kind=FrameKind.THOUGHT,
                label='Thinking',
                text=chunk[:_BUS_TEXT_CAP],
                meta={'stream': 'start'},
            ))
        else:
            _emit(Frame(
                kind=FrameKind.THOUGHT,
                label='Thinking',
                text=chunk[:_BUS_TEXT_CAP],
                meta={'stream': 'append'},
            ))

    def _tool_result(source, event):
        bus.close_thinking()
        output = str(getattr(event, 'output', '') or '').strip()
        if not output:
            return
        name = (getattr(event, 'tool_name', None) or 'tool')[:200]
        _emit(Frame(
            kind=FrameKind.THOUGHT,
            label=name,
            text=output[:_BUS_TEXT_CAP],
            meta={'tool_result': True},
        ))

    with _temporary_handlers([
        (AgentReasoningCompletedEvent, _plan),
        (LLMThinkingChunkEvent, _thinking),
        (ToolUsageFinishedEvent, _tool_result),
    ]):
        yield bus


def build_crew(agents, tasks, *, process='sequential', manager_agent=None,
               memory=False, cache=False, planning=False, max_rpm=None,
               verbose=False, stream=False):
    """A real multi-agent Crew from our own group config.

    Kept here with every other crewai import: a group is our concept, a Crew
    is theirs, and this is the only line between them.
    """
    from crewai import Crew, Process

    kwargs = dict(
        agents=list(agents),
        tasks=list(tasks),
        process=Process.hierarchical if process == 'hierarchical' else Process.sequential,
        memory=memory,
        cache=cache,
        planning=planning,
        verbose=verbose,
    )
    if stream:
        kwargs['stream'] = True
    if max_rpm:
        kwargs['max_rpm'] = max_rpm
    if manager_agent is not None and process == 'hierarchical':
        kwargs['manager_agent'] = manager_agent
    return Crew(**kwargs)


def kickoff(crew) -> str:
    """Run a crew to completion and hand back its final output as text."""
    result = crew.kickoff()
    return str(getattr(result, 'raw', '') or result or '')


def decide_with_delegation(manager, coworkers, prompt, expected_output) -> str:
    """One non-streaming Crew kickoff for an internal decision that needs a
    second opinion — the manager can ask a coworker via CrewAI's own
    delegation tools (they're real Crew coworkers, not a custom tool of
    ours), then answers. Nobody watches this happen, so no streaming.
    """
    from crewai import Crew, Process

    manager_agent = build_agent(manager, streaming=False, allow_delegation=True)
    coworker_agents = [build_agent(a, streaming=False, allow_delegation=False) for a in coworkers]
    task = build_task(prompt, expected_output, manager_agent)
    crew = Crew(agents=[manager_agent, *coworker_agents], tasks=[task], process=Process.sequential)
    result = crew.kickoff()
    return str(getattr(result, 'raw', '') or '')


def complete(model, messages, temperature=None) -> str:
    """One non-streaming completion, outside any Crew.

    Used for engine-internal work that isn't a user-facing turn — summarising
    dropped history, today. Deliberately not routed through a Crew/Task: there
    is no agent persona involved and no reason to pay for that machinery.
    """
    from crewai import LLM

    kwargs = dict(model=model)
    if temperature is not None:
        kwargs['temperature'] = temperature
    return LLM(**kwargs).call(messages) or ''


# ── Message array → Task description ─────────────────────────────────
# The canonical form of a conversation is a role-tagged array (see
# engine.frames.Context). CrewAI's Task takes a single description string, so
# this adapter has to flatten it — and that flattening lives HERE, not in the
# engine, because it is this adapter's limitation and nothing else's.
#
# Worth knowing what is lost: with a real message array the model is told
# structurally which turns were its own. Flattened, it has to infer that from
# the `You:`/`User:` labels — which also means a user who types a line
# beginning "You:" can forge an assistant turn. A provider adapter passing
# `messages` through natively would not have that problem.
SPEAKER = {'user': 'User', 'assistant': 'You', 'system': 'Context'}


def messages_to_description(messages, instruction, latest):
    """Flatten a canonical message array into a Task description."""
    lines = []
    for m in messages:
        role = m.get('role', 'user')
        content = (m.get('content') or '').strip()
        if not content:
            continue
        if role == 'system':
            lines.append(content)
        else:
            lines.append(f'{SPEAKER.get(role, role)}: {content}')

    history_block = '\n'.join(lines)
    context = f'Conversation so far:\n{history_block}\n\n' if history_block else ''
    return f'{instruction}\n\n{context}Latest user message:\n{latest}'


# ── Running ──────────────────────────────────────────────────────────

def run(crew_agent, task, verbose=False):
    """Execute one task and yield Frames.

    Never raises for a provider, network or config failure: those are normal
    operating conditions for this app, so they come back as an ERROR frame and
    the caller stays a plain loop. Always ends in exactly one terminal frame.

    Kickoff runs on a worker thread. The request thread polls an inbox so
    thinking/tool-result Frames and SSE heartbeats can flow during the long
    gaps where `for chunk in streaming` would otherwise block (Slack pagination
    is ~30s — idle SSE was getting cancelled around 15s).

    On client disconnect we only set a cancel flag. Closing the CrewAI
    iterator must happen on the worker thread — calling `.close()` from the
    request thread while the worker is inside `for chunk in streaming` raises
    `ValueError: generator already executing` (BrokenPipe → GeneratorExit).
    """
    import threading
    import time
    from queue import Empty, SimpleQueue

    from crewai import Crew, Process
    from crewai.types.streaming import StreamChunkType

    inbox = SimpleQueue()  # ('frame', Frame) | ('chunk', chunk) | ('stop',) | ('error', exc)
    streaming_box = {'stream': None}
    cancel = threading.Event()
    parts = []

    def emit_frame(frame):
        if not cancel.is_set():
            inbox.put(('frame', frame))

    def worker():
        streaming = None
        try:
            with stream_bus_frames(emit=emit_frame):
                crew = Crew(
                    agents=[crew_agent],
                    tasks=[task],
                    process=Process.sequential,
                    stream=True,
                    verbose=verbose,
                )
                streaming = crew.kickoff()
                streaming_box['stream'] = streaming
                for chunk in streaming:
                    if cancel.is_set():
                        break
                    inbox.put(('chunk', chunk))
                if not cancel.is_set():
                    inbox.put(('stop', None))
        except Exception as exc:
            if not cancel.is_set():
                logger.exception('CrewAI run failed')
                inbox.put(('error', exc))
        finally:
            # Same thread that iterates the stream — safe to close here.
            if streaming is not None and not getattr(streaming, 'is_completed', False):
                try:
                    streaming.close()
                except (ValueError, RuntimeError):
                    pass
                except Exception:
                    logger.debug('CrewAI stream close after cancel', exc_info=True)

    thread = threading.Thread(target=worker, name='crewai-stream', daemon=True)
    thread.start()
    finished_ok = False

    try:
        last_ping = time.monotonic()
        while True:
            try:
                kind, payload = inbox.get(timeout=0.5)
            except Empty:
                if cancel.is_set():
                    return
                if time.monotonic() - last_ping >= 2.0:
                    yield Frame(kind=FrameKind.HEARTBEAT)
                    last_ping = time.monotonic()
                if not thread.is_alive() and inbox.empty():
                    yield Frame(
                        kind=FrameKind.ERROR,
                        text='The agent run ended without a final reply.',
                    )
                    return
                continue

            last_ping = time.monotonic()

            if kind == 'frame':
                yield payload
                continue

            if kind == 'error':
                exc = payload
                yield Frame(
                    kind=FrameKind.ERROR,
                    label=type(exc).__name__,
                    text=f'The agent run failed: {type(exc).__name__}: {exc}',
                )
                return

            if kind == 'stop':
                finished_ok = True
                break

            # kind == 'chunk'
            chunk = payload
            if chunk.chunk_type == StreamChunkType.TOOL_CALL:
                call = chunk.tool_call
                yield Frame(
                    kind=FrameKind.TOOL,
                    label=getattr(call, 'tool_name', '') or 'tool',
                    tool=ToolCall(
                        name=getattr(call, 'tool_name', '') or 'tool',
                        arguments=str(getattr(call, 'arguments', '') or ''),
                        call_id=str(getattr(call, 'tool_id', '') or ''),
                        index=getattr(call, 'index', 0) or 0,
                    ),
                    meta=_meta(chunk),
                )
                continue

            delta = chunk.content or ''
            if delta:
                parts.append(delta)
                yield Frame(kind=FrameKind.TEXT, text=delta, meta=_meta(chunk))

    finally:
        # Request thread must NOT call streaming.close() — the worker may be
        # mid-iteration. Flag cancel; worker closes on the next chunk / exit.
        cancel.set()
        thread.join(timeout=2)

    if not finished_ok:
        # Client disconnect / cancel — ChatRunner settles the run CANCELLED.
        return

    reply = ''.join(parts).strip() or _final_text(streaming_box['stream'])
    if not reply:
        yield Frame(kind=FrameKind.ERROR,
                    text='The agent finished without producing any output.')
        return

    yield Frame(kind=FrameKind.DONE, text=reply)


def _meta(chunk):
    return {
        'task_id': getattr(chunk, 'task_id', '') or '',
        'task_name': getattr(chunk, 'task_name', '') or '',
        'agent_id': getattr(chunk, 'agent_id', '') or '',
        'agent_role': getattr(chunk, 'agent_role', '') or '',
    }


def _final_text(streaming):
    """Last resort when no text chunk arrived — the run's own final output.
    Guarded because `.result` re-raises whatever the run failed with."""
    if streaming is None:
        return ''
    try:
        result = streaming.result
    except Exception:
        return ''
    return (getattr(result, 'raw', None) or '').strip()
