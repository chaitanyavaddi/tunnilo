"""What a run emits, in our vocabulary.

These are the whole contract between the engine and its callers. Nothing here
imports crewai or mentions one of its types, which is the point: a caller
pattern-matches on `FrameKind` and stays correct if the adapter underneath
changes completely.
"""
from dataclasses import dataclass, field


class FrameKind:
    """A run's observable moments.

    Not a TextChoices enum: these never reach the database (a reply is
    persisted as one message, not as hundreds of delta rows), so they have no
    business being a model field's choices.
    """
    STATUS = 'status'      # a phase worth showing the user ("Thinking")
    TEXT   = 'text'        # a delta to append to the reply
    TOOL   = 'tool'        # the agent called a tool
    DONE   = 'done'        # finished; `text` is the complete reply
    ERROR  = 'error'       # failed; `text` is the reason, fit to show a user
    # Keep the SSE connection alive during long tool/LLM gaps (no UI change).
    HEARTBEAT = 'heartbeat'

    # Run lifecycle. Emitted around a kickoff so a caller can record that work
    # started and finished without inferring it from the absence of frames —
    # which is what the activity feed needs and a text stream cannot give it.
    CREW_STARTED   = 'crew_started'
    CREW_FINISHED  = 'crew_finished'
    AGENT_STARTED  = 'agent_started'
    AGENT_FINISHED = 'agent_finished'

    # Internals from the adapter (CrewAI event bus): reasoning plan, model
    # thinking chunks, tool results. Chat streams these into the step list;
    # multi-agent crew runs also use them for the activity disclosure.
    THOUGHT = 'thought'

    LIFECYCLE = (CREW_STARTED, CREW_FINISHED, AGENT_STARTED, AGENT_FINISHED)
    ALL = (STATUS, TEXT, TOOL, DONE, ERROR, HEARTBEAT, THOUGHT, *LIFECYCLE)
    TERMINAL = (DONE, ERROR)


@dataclass(frozen=True)
class ToolCall:
    """One tool invocation. `arguments` is raw JSON as the model produced it —
    unparsed on purpose, since it's shown rather than acted on."""
    name: str
    arguments: str = ''
    call_id: str = ''
    index: int = 0


@dataclass
class Frame:
    kind: str
    text: str = ''
    label: str = ''
    tool: ToolCall = None
    # Provenance, for callers that fan several runs into one place. Populated
    # from whatever the adapter knows; empty is valid.
    meta: dict = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.kind in FrameKind.TERMINAL


@dataclass(frozen=True)
class Turn:
    """One side of a conversation, as the engine wants it.

    Callers own their own storage — this is the shape they translate *into*,
    so the engine never has to know about ChatMessage or any other model.
    """
    role: str      # 'user' | 'assistant'
    content: str


@dataclass(frozen=True)
class Context:
    """A turn's assembled prompt, in the canonical role-tagged form.

    `messages` is the shape every provider takes natively —
    `[{'role': 'user', 'content': ...}, ...]`, oldest first, the new user
    message last. Adapters that can't accept an array (CrewAI's Task takes a
    description string) flatten it themselves; the flattening is a property of
    one adapter, not of the conversation.

    The summary fields exist so a caller can persist them. Summarising costs an
    LLM call, so recomputing it every turn would be both slow and expensive —
    and it would change the prompt's prefix on every turn, which is exactly
    what defeats provider-side prefix caching. Store `summary` and
    `summary_covers`, hand them back next turn, and the prefix stays stable
    until the next fold.
    """
    messages: tuple = ()
    summary: str = ''
    # How many of the caller's leading history turns `summary` accounts for.
    summary_covers: int = 0
    # Turns folded into the summary by *this* call; > 0 means the caller has a
    # new summary worth persisting.
    folded: int = 0
    estimated_tokens: int = 0
    # Memories recalled for this turn, for logging and for showing a user what
    # the agent brought in. Empty when memory is off for this agent.
    recalled: tuple = ()

    @property
    def summary_changed(self) -> bool:
        return self.folded > 0


# The two processes a crew can run under, in the engine's own vocabulary so a
# caller does not have to spell either as a bare string and get it subtly
# wrong — which is exactly how a manager once ended up named on a sequential
# crew, a combination CrewAI refuses to build.
SEQUENTIAL   = 'sequential'
HIERARCHICAL = 'hierarchical'


@dataclass(frozen=True)
class CrewSpec:
    """A multi-agent run, described in our vocabulary.

    The engine already takes our Agent rows; this is the same idea one level
    up, so a caller can hand over "these agents, this process, these flags"
    without the caller ever importing crewai.

    This is what made agent groups removable without touching the engine: a
    crew was only ever "these agents and this chair", and a stored roster row
    was one way of saying that, not the only one.
    """
    name: str = ''
    agents: tuple = ()
    process: str = SEQUENTIAL
    manager_agent: object = None
    memory_enabled: bool = False
    cache_enabled: bool = False
    planning_enabled: bool = False
    max_rpm: int = None
    verbose: bool = False
    # Built CrewAI tool instances handed to the crew's members, for abilities
    # that are not a catalogue Tool row — closing the ticket this crew is
    # answering about, say. The same seam `converse` already gives a 1:1 turn;
    # a crew had no way to reach it, so an agent that said it would close a
    # request had nothing to close it with.
    #
    # Members only. A chair is never given these: CrewAI refuses to build a
    # hierarchical crew whose manager has tools at all.
    extra_tools: tuple = ()

    @property
    def is_runnable(self) -> bool:
        return bool(self.agents)
