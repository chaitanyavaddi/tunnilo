"""The execution engine: our domain rows in, our domain events out.

This package is the only place in the codebase that knows CrewAI exists. Any
app — chats, crews, flows, tasks — talks to `engine.commands` in our own
vocabulary (an Agent, a Conversation, a Turn, some Frames) and never imports
`crewai`, never sees a `Crew`, a `Task` or a `StreamChunk`.

Why the boundary is worth having:

  * CrewAI 1.x moves fast and has surprised us more than once — `stream=True`
    on a Crew silently not streaming without `stream=True` on the LLM, its
    telemetry installing process-wide signal handlers, a model disappearing
    from under a provider. Each of those is a one-file fix in here instead of
    a hunt through every caller.
  * Chat is one agent and one turn; crews are many. Those want different
    execution strategies but the same translation of an Agent row into a
    running agent. `adapters/` holds the translation, `service.py` holds the
    strategies.
  * Swapping CrewAI for a provider SDK on the chat path (or anywhere else)
    becomes a new adapter, not a rewrite of the callers.

Public surface — import from `engine.commands`, never from `engine.service`,
`engine.memory` or `engine.adapters`:

    from engine.commands import converse, Frame, FrameKind, ToolCall
    from engine.commands import available_models, missing_credential

    for frame in converse(agent, history, 'hello'):
        ...
"""
