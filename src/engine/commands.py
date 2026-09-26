"""The engine's public surface — every function another app is allowed to
call. Nothing here does business logic of its own; it's a flat index over
service.py (run an Agent), memory.py (cross-conversation recall) and
credentials.py (what's configured on this deployment).

Other apps import from here, never from engine.service, engine.memory or
engine.adapters directly — see engine/__init__.py's own docstring for why
that boundary exists.
"""
from engine.credentials import (
    accepted_env_vars,
    available_models,
    missing_credential,
    required_env_var,
)
from engine.frames import Context, CrewSpec, Frame, FrameKind, ToolCall, Turn
from engine.memory import (
    configured as memory_configured,
    enabled as memory_enabled,
    forget_chat as memory_forget_chat,
    forget_user as memory_forget_user,
    recall as memory_recall,
    remember as memory_remember,
    scope_for as memory_scope_for,
    scope_for_chat as memory_scope_for_chat,
)
from engine.service import (
    build_context,
    converse,
    decide,
    decide_with_help,
    preflight,
    run_crew,
    run_task,
    turn,
)
from engine.tokens import estimate_tokens

__all__ = [
    'accepted_env_vars', 'available_models', 'missing_credential', 'required_env_var',
    'Context', 'CrewSpec', 'Frame', 'FrameKind', 'ToolCall', 'Turn',
    'memory_configured', 'memory_enabled', 'memory_forget_chat', 'memory_forget_user',
    'memory_recall', 'memory_remember', 'memory_scope_for', 'memory_scope_for_chat',
    'build_context', 'converse', 'decide', 'decide_with_help', 'preflight', 'run_crew', 'run_task', 'turn',
    'estimate_tokens',
]
