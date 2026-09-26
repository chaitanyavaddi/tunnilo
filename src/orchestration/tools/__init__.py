"""CrewAI tools for the platform's own agents.

Nothing is re-exported here on purpose: importing a tool pulls CrewAI's
dependency tree, so callers reach for `orchestration.tools.providers` (or
let TurnToolRegistry resolve it by path) only when a turn actually runs.
"""
