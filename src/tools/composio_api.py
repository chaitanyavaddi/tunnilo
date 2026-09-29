"""Back-compat shim — catalogue REST lives in `core.composio`.

Keep importing from here if you must; new code should use `core.composio`.
The CrewAI execution path still uses the official SDK in
`engine.crewai_tools.composio_provider` and must not be redirected through
this module.
"""
from core.composio import (  # noqa: F401
    BASE,
    TIMEOUT,
    ComposioApiError,
    ComposioError,
    categories,
    org_user_id,
    person_user_id,
    revoke,
    risk_for,
    start_connect,
    toolkit,
    toolkits,
    tools,
    EXTERNAL_VERBS,
)
