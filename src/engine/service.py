"""Run one of our Agents, in our own vocabulary — the functions engine.commands
exposes as engine.converse/build_context/decide/decide_with_help/run_task.

Callers pass domain objects and get Frames back. They never name a Crew, a
Task or a Process, and they never import crewai.

Two responsibilities, deliberately separated:

  build_context()  assembles a turn's prompt — canonical role-tagged
                   messages, trimmed to a token budget, with anything that
                   didn't fit folded into a running summary.
  converse()       runs it and yields Frames.

They're separate calls rather than one because summarising has a side effect
worth keeping: it costs an LLM call, so the result must be persisted by the
caller and handed back next turn. A single function would have to either
recompute the summary every turn (slow, expensive, and it breaks prefix
caching) or hide a write inside a generator.

    ctx = build_context(agent, history, message,
                        summary=chat.context_summary,
                        summary_covers=chat.context_summary_turns)
    if ctx.summary_changed:
        ChatService.save_summary(chat, ctx.summary, ctx.summary_covers)
    for frame in converse(agent, ctx):
        ...

converse() yields lazily and terminates in exactly one DONE or ERROR frame.
Closing the generator early cancels the underlying run — which is what makes
an abandoned HTTP stream stop costing provider tokens.
"""
import logging

# ponytail: reads django.conf.settings directly for CHAT_SUMMARY_MODEL
# (CHAT_CONTEXT_TOKEN_BUDGET is already override-able via build_context's
# own token_budget kwarg). Thread a summary_model kwarg through the same way
# if engine ever needs to run without Django configured.
from django.conf import settings

from engine import memory
from engine.credentials import missing_credential
from engine.frames import (
    HIERARCHICAL, Context, CrewSpec, Frame, FrameKind, Turn,
)
from engine.tokens import estimate_messages_tokens, estimate_tokens

logger = logging.getLogger(__name__)

# How much of a conversation to carry into a turn. This is a *cost* control,
# not a capacity one — the models we target have context windows far larger
# than this, but every turn re-sends the whole history, so an unbounded
# transcript means a bill that grows with the square of the conversation.
DEFAULT_TOKEN_BUDGET = 6000

# Never fold so aggressively that the agent loses the thread it's mid-way
# through. These most-recent turns are always sent verbatim, even if that
# overshoots the budget — a reply that ignores the question it was asked is
# worse than a slightly expensive one.
#
# Corollary worth knowing: if this many recent turns don't themselves fit in
# the budget (a tiny budget, or someone pasting huge messages), the floor wins
# and every turn will trigger a fold, since the conversation can never get
# back under. That's inherent to preferring a coherent reply over a cheap one
# — but it's a reason to keep CHAT_CONTEXT_TOKEN_BUDGET comfortably above
# four typical turns.
MIN_VERBATIM_TURNS = 4

# Hysteresis. Folding is triggered at the budget (the high-water mark) but
# compacts down to this fraction of it, leaving headroom for several more
# turns before the next fold.
#
# Without this, a conversation sitting at the budget folds on *every* turn:
# one summarisation LLM call per message, and — worse — a prompt prefix that
# changes every turn, which defeats the provider-side prefix caching the
# summary exists to protect. Measured before adding it: two consecutive turns
# both summarised. One fold every several turns is the intent.
LOW_WATER_FRACTION = 0.6

CONVERSE_INSTRUCTION = (
    'You are in an ongoing conversation with a user. '
    'Fulfill their latest request end-to-end when you can: use tools to '
    'look up whatever the APIs need; do not ask them for provider ids or '
    'other internals. Reply in your own voice with the outcome. '
    'If a needed capability is not in your tool list, say so plainly and '
    'follow your tool guidance (request access) — never claim you did '
    'something when no tool call backed it.'
)
CONVERSE_EXPECTED = (
    'The request carried out with tools where needed, then a short '
    'user-facing reply. Prefer completing the work over asking the user '
    'for API ids or similar internals. If a required tool is missing, the '
    'reply tells them the next step from Request tool access — not a quiz '
    'for provider fields.'
)

SUMMARY_INSTRUCTION = (
    'Below is the earlier part of a conversation between a user and an '
    'assistant. Condense it into a brief factual digest that lets the '
    'assistant continue the conversation without having read it.\n\n'
    'Keep: decisions made, facts and preferences the user stated, names, '
    'numbers, and anything left unresolved. Drop: pleasantries, restatements, '
    'and your own commentary. Write plain prose in the third person, no '
    'headings, under 200 words. Output only the digest.'
)
SUMMARY_PREFIX = 'Summary of earlier conversation: '
# Worded defensively on purpose. With a bare "what you remember about this
# person" header, a Gemini agent asked about a figure that wasn't in memory
# invented one ("around 1,200 patients") rather than admitting it didn't know
# — the failure mode a recall block invites, because it signals that prior
# knowledge exists without bounding it. For a medical-domain agent that is
# worse than having no memory at all, so the block states its own limits.
MEMORY_PREFIX = (
    'You have spoken with this person before. The bullet points below are the '
    'ONLY things you remember about them. Treat them as reliable, but do not '
    'infer, extrapolate or invent any further detail from them. If asked about '
    'something that is neither listed below nor present in the current '
    'conversation, say plainly that you do not have it — never guess a name, '
    'number, date or figure.'
)


# ── Preflight ────────────────────────────────────────────────────

def preflight(agent):
    """The reason this agent can't run, in words fit to show a user — or
    None if it can. Callers use this to fail before starting a stream,
    rather than opening one only to put an error in it.
    """
    missing = missing_credential(agent.llm_model or 'openai/gpt-4o')
    if missing:
        return (f'No API credentials configured. Set {missing} in your .env '
                f'(or the environment) to run "{agent.llm_model}".')
    return None


# ── Context assembly ─────────────────────────────────────────────

def build_context(agent, history=(), message='', *, summary='',
                  summary_covers=0, token_budget=None,
                  memory_scope=None, chat_id=None):
    """Assemble one turn's prompt.

    `history` is the caller's full conversation, oldest first, as Turns
    (or anything with .role/.content). `summary`/`summary_covers` are what
    a previous call produced — pass them back so already-summarised turns
    aren't summarised again.

    `memory_scope` (from memory.scope_for) opts this turn into
    cross-conversation memory: relevant memories are recalled and prefixed
    to the prompt, and whatever gets folded out of history is written back.
    An opaque string on purpose — the engine never learns what an org or a
    user is.

    Returns a Context. When `folded > 0` the summary is new and the caller
    should persist it.
    """
    budget = token_budget or getattr(
        settings, 'CHAT_CONTEXT_TOKEN_BUDGET', DEFAULT_TOKEN_BUDGET)

    turns = [t for t in (history or ()) if getattr(t, 'content', '')]

    # Turns the stored summary already accounts for are gone for good;
    # only what follows is still verbatim.
    covered = max(0, min(summary_covers, len(turns)))
    pending = turns[covered:]

    # Recall before budgeting, so remembered context is paid for out of
    # the same allowance as history rather than silently added on top.
    recalled = memory.recall(agent, memory_scope, message) if memory_scope else []
    memory_block = _memory_block(recalled)

    # Reserve room for the summary, the memories and the new message
    # before deciding how much history fits.
    reserved = estimate_tokens(message) + estimate_tokens(memory_block)
    if summary:
        reserved += estimate_tokens(SUMMARY_PREFIX + summary)

    available = budget - reserved
    pending_tokens = sum(estimate_tokens(t.content) + 4 for t in pending)

    if pending_tokens <= available:
        # Under the high-water mark: send it all, fold nothing, spend
        # nothing. Crucially the prefix is unchanged from last turn.
        keep, overflow = pending, []
    else:
        # Over budget — compact to the low-water mark so the next several
        # turns fit without another fold.
        keep, overflow = _fit(pending, int(available * LOW_WATER_FRACTION))

    # Anything that no longer fits gets folded into the summary rather
    # than dropped. This is the whole point: a sliding window silently
    # loses the start of a conversation, and because the oldest turn falls
    # off every single turn it also changes the prompt's prefix every
    # time, which defeats provider-side caching precisely when the
    # conversation is long enough for caching to matter.
    folded = 0
    if overflow:
        new_summary = _fold(agent, summary, overflow)
        if new_summary:
            summary = new_summary
            folded = len(overflow)
            covered += folded
            # A fold is the right moment to write memory, and the only
            # one: the digest is already paid for and is exactly the kind
            # of distilled fact worth keeping, where raw turns are mostly
            # chatter. It also means writes happen every few turns rather
            # than every turn — which matters, because a write costs ~6s
            # even queued behind a pool.
            if memory_scope:
                memory.remember(agent, memory_scope, new_summary, chat_id=chat_id)
        else:
            # Summarising failed (provider down, no credential). Degrade to
            # the old behaviour — drop them — rather than fail the turn.
            logger.warning('Could not summarise %s dropped turns; '
                           'falling back to discarding them', len(overflow))
            covered += len(overflow)

    messages = []
    if memory_block:
        # Ahead of the summary: what the agent knows about the person is
        # standing context, older and more general than this conversation.
        messages.append({'role': 'system', 'content': memory_block})
    if summary:
        # A system message, not a user one: this is context about the
        # conversation, not something anybody said in it.
        messages.append({'role': 'system',
                         'content': SUMMARY_PREFIX + summary})
    for t in keep:
        messages.append({'role': t.role, 'content': t.content})
    if message:
        messages.append({'role': 'user', 'content': message})

    return Context(
        messages=tuple(messages),
        summary=summary,
        summary_covers=covered,
        folded=folded,
        estimated_tokens=estimate_messages_tokens(messages),
        recalled=tuple(recalled),
    )


def _memory_block(recalled):
    if not recalled:
        return ''
    lines = '\n'.join(f'- {m}' for m in recalled)
    return f'{MEMORY_PREFIX}\n{lines}'


def _fit(turns, budget):
    """Split `turns` into (kept, overflow) newest-first by budget.

    Walks backwards from the most recent, because recency is what a reply
    depends on. MIN_VERBATIM_TURNS are kept whatever the budget says.
    """
    if budget <= 0:
        keep = turns[-MIN_VERBATIM_TURNS:] if turns else []
        return keep, turns[:len(turns) - len(keep)]

    kept, used = [], 0
    for turn in reversed(turns):
        cost = estimate_tokens(turn.content) + 4
        if used + cost > budget and len(kept) >= MIN_VERBATIM_TURNS:
            break
        kept.append(turn)
        used += cost
    kept.reverse()
    return kept, turns[:len(turns) - len(kept)]


def _fold(agent, existing_summary, turns):
    """Summarise `turns` into (or onto) a running digest.

    Returns '' on any failure — the caller degrades rather than failing
    the user's turn over a housekeeping call.
    """
    from engine.adapters import crewai_adapter as adapter

    model = (getattr(settings, 'CHAT_SUMMARY_MODEL', None)
             or agent.llm_model or 'openai/gpt-4o')
    if missing_credential(model):
        return ''

    speaker = {'user': 'User', 'assistant': 'Assistant'}
    block = '\n'.join(
        f'{speaker.get(t.role, t.role)}: {t.content}' for t in turns
    )
    carry = (f'\n\nA digest of even earlier turns already exists; fold it '
             f'in rather than repeating it:\n{existing_summary}'
             if existing_summary else '')

    try:
        out = adapter.complete(
            model,
            [{'role': 'user',
              'content': f'{SUMMARY_INSTRUCTION}{carry}\n\n---\n{block}'}],
            temperature=0,
        )
    except Exception:
        logger.exception('Summarising conversation history failed')
        return ''
    return ' '.join((out or '').split())


# ── Execution ────────────────────────────────────────────────────

def converse(agent, context=None, *, history=(), message='', extra_tools=None,
             user=None):
    """One conversational turn.

    Pass a Context from build_context(), or `history`/`message` for the
    convenience path (which builds a Context with no stored summary — fine
    for short conversations, but a long-lived chat should persist the
    summary and pass it back).

    Delegation is forced off: a single-agent chat has nobody to delegate
    to, whatever the agent's own setting says. `extra_tools` are built
    CrewAI tool instances the caller wants available for just this turn
    (e.g. a Task-scoped close-this-task tool) — see build_agent.
    """
    from engine.adapters import crewai_adapter as adapter

    blocked = preflight(agent)
    if blocked:
        yield Frame(kind=FrameKind.ERROR, text=blocked)
        return

    if context is None:
        context = build_context(agent, history, message)

    yield Frame(kind=FrameKind.AGENT_STARTED, label=agent.name)
    yield Frame(kind=FrameKind.STATUS, label='Thinking')

    latest = ''
    prior = list(context.messages)
    if prior and prior[-1].get('role') == 'user':
        latest = prior.pop()['content']

    description = adapter.messages_to_description(
        prior, CONVERSE_INSTRUCTION, latest)

    crew_agent = adapter.build_agent(agent, streaming=True, allow_delegation=False,
                                     extra_tools=extra_tools, user=user)
    task = adapter.build_task(description, CONVERSE_EXPECTED, crew_agent)
    yield from adapter.run(crew_agent, task, verbose=agent.verbose)
    yield Frame(kind=FrameKind.AGENT_FINISHED, label=agent.name)


def decide(agent, prompt: str) -> str:
    """One non-streaming, non-conversational completion — for internal
    decisions nobody watches happen (e.g. triage routing a new Task),
    same reasoning as the history-summary call above: no persona, no
    Crew machinery, just an answer."""
    from engine.adapters import crewai_adapter as adapter

    if preflight(agent):
        return ''
    try:
        return adapter.complete(
            agent.llm_model or 'openai/gpt-4o',
            [{'role': 'user', 'content': prompt}],
            temperature=0,
        ) or ''
    except Exception:
        logger.exception('engine.decide failed')
        return ''


def decide_with_help(manager, coworkers, prompt: str, expected_output: str) -> str:
    """Like `decide`, but the manager can ask a coworker first — a real
    Crew, real delegation, still nobody watching it stream."""
    from engine.adapters import crewai_adapter as adapter

    if preflight(manager):
        return ''
    try:
        return adapter.decide_with_delegation(manager, coworkers, prompt, expected_output)
    except Exception:
        logger.exception('engine.decide_with_help failed')
        return ''


def run_task(agent, description, expected_output=''):
    """One task, no conversation around it — what a scheduled run or a
    single step of a flow needs."""
    from engine.adapters import crewai_adapter as adapter

    blocked = preflight(agent)
    if blocked:
        yield Frame(kind=FrameKind.ERROR, text=blocked)
        return

    yield Frame(kind=FrameKind.AGENT_STARTED, label=agent.name)
    yield Frame(kind=FrameKind.STATUS, label='Working')

    crew_agent = adapter.build_agent(agent, streaming=True)
    task = adapter.build_task(
        description,
        expected_output or 'The completed result of the task.',
        crew_agent,
    )
    yield from adapter.run(crew_agent, task, verbose=agent.verbose)
    yield Frame(kind=FrameKind.AGENT_FINISHED, label=agent.name)


def run_crew(spec: CrewSpec, description, expected_output='', *, user=None):
    """A whole group of agents on one piece of work.

    Yields the same Frames a single-agent run does, bracketed by CREW_STARTED
    and CREW_FINISHED so a caller can record that the group convened without
    inferring it from the text. Non-streaming underneath: several agents
    talking to each other produce interleaved output that reads as noise, so
    the group's answer arrives whole.

    `user` is the requester the crew acts for — required for Composio apps
    connected in personal mode (Gmail, Docs, …). Without it, specialists
    build with no account and report that their tools are missing.
    """
    from engine.adapters import crewai_adapter as adapter

    if not spec.is_runnable:
        yield Frame(kind=FrameKind.ERROR, text='This group has no agents in it yet.')
        return

    lead = spec.manager_agent or spec.agents[0]
    blocked = preflight(lead)
    if blocked:
        yield Frame(kind=FrameKind.ERROR, text=blocked)
        return

    yield Frame(kind=FrameKind.CREW_STARTED, label=spec.name,
                meta={'agents': [a.name for a in spec.agents]})

    # The kickoff is blocking, so everything the agents do happens inside it.
    # It is collected and replayed as Frames afterwards rather than yielded
    # live: a generator cannot yield from inside someone else's callback, and
    # the caller wants the whole deliberation together anyway.
    steps = []
    try:
        extra_tools = list(spec.extra_tools)
        crew_agents = [
            adapter.build_agent(a, streaming=False,
                                allow_delegation=len(spec.agents) > 1,
                                extra_tools=extra_tools, user=user)
            for a in spec.agents
        ]
        # A manager only chairs when the process says so, and the two have to
        # be decided together. They used to be decided twice: the task dropped
        # its agent whenever a manager was named, while the crew ignored that
        # manager unless the process was hierarchical. A spec that named one
        # on a sequential process therefore produced a task with no agent and
        # no manager to assign it — which CrewAI refuses to build at all
        # ("Agent is missing in the task"), reaching the caller as nothing
        # more than an empty reply.
        chaired = spec.manager_agent is not None and spec.process == HIERARCHICAL
        # No extra_tools on the chair: CrewAI refuses a manager that has any
        # ("Manager agent should not have tools"), and a hierarchical crew
        # simply will not build. The specialists carry them, which is where
        # they belong anyway — the chair delegates, the doer acts.
        manager = (adapter.build_agent(spec.manager_agent, streaming=False,
                                       allow_delegation=True, user=user)
                   if chaired else None)
        # In a hierarchical crew the manager decides who does what, so the
        # task must not already name an agent — naming one is what makes
        # CrewAI hand the whole job to it and skip the delegation entirely.
        task = adapter.build_task(
            description,
            expected_output or 'The completed result of the task.',
            None if chaired else crew_agents[0],
        )
        crew = adapter.build_crew(
            crew_agents, [task],
            process=spec.process, manager_agent=manager,
            memory=spec.memory_enabled, cache=spec.cache_enabled,
            planning=spec.planning_enabled, max_rpm=spec.max_rpm,
            verbose=spec.verbose,
        )
        with adapter.observe() as observed:
            reply = adapter.kickoff(crew)
        steps = observed
    except Exception as exc:
        logger.exception('Group run failed')
        yield Frame(kind=FrameKind.ERROR, label=type(exc).__name__,
                    text=f'The group run failed: {type(exc).__name__}: {exc}')
        return

    for who, said, tool, detail in steps:
        if said or tool:
            yield Frame(kind=FrameKind.THOUGHT, label=who, text=said,
                        meta={'tool': tool, 'detail': detail})

    yield Frame(kind=FrameKind.CREW_FINISHED, label=spec.name)
    if not reply.strip():
        yield Frame(kind=FrameKind.ERROR,
                    text='The group finished without producing any output.')
        return
    yield Frame(kind=FrameKind.DONE, text=reply.strip())


# ── Helpers ──────────────────────────────────────────────────────

def turn(role, content):
    """Build a Turn without importing engine.frames at the call site."""
    return Turn(role=role, content=content)
