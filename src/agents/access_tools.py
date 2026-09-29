"""Turn tool: resolve a missing tool and tell the human what to do.

Internal Tunnel tool (not a third-party action). When the agent lacks a
capability, it calls this instead of improvising. We look up policy +
operation wiring and return a draft card: either "send a permission request"
or "enable this tool on operation X".
"""
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field, model_validator


class RequestToolAccessInput(BaseModel):
    tool_slug: str = Field(
        default='',
        description=(
            'Stable id of the missing tool, e.g. SLACK_UPDATES_A_SLACK_MESSAGE. '
            'Prefer this field.'
        ),
    )
    action_slug: str = Field(
        default='',
        description='Alias for tool_slug (same value).',
    )
    reason: str = Field(
        ...,
        description=(
            'One sentence: what the user asked for and why this tool is needed.'
        ),
    )

    @model_validator(mode='after')
    def _require_slug(self):
        if not (self.tool_slug or self.action_slug):
            raise ValueError('tool_slug is required')
        return self


class RequestToolAccessTool(BaseTool):
    name: str = 'Request tool access'
    description: str = (
        'Call this whenever the user needs a capability that is not in your '
        'tool list — before saying you cannot help. Do not substitute a '
        'different write tool. This looks up whether the human should enable '
        'the tool on an operation or send a permission request, and shows '
        'them a card with the right next step. Pass the exact tool_slug when '
        'you know it (from search or docs).'
    )
    args_schema: Type[BaseModel] = RequestToolAccessInput
    org_id: int
    team_id: int | None = None
    agent_id: int
    user_id: int | None = None

    def _run(self, tool_slug: str = '', reason: str = '',
             action_slug: str = '', **kwargs) -> str:
        # Ignore unexpected kwargs — CrewAI occasionally forwards extras.
        from agents.access_requests import draft_access_request

        slug = (
            tool_slug
            or action_slug
            or kwargs.get('tool_slug')
            or kwargs.get('action_slug')
            or ''
        ).strip()
        draft = draft_access_request(
            org_id=self.org_id,
            team_id=self.team_id,
            agent_id=self.agent_id,
            user_id=self.user_id,
            tool_slug=slug,
            reason=(reason or kwargs.get('reason') or '').strip(),
        )
        # Prefixed JSON for the chat UI card; plain lines for the model to speak.
        return (
            'ACCESS_REQUEST_DRAFT::' + draft.to_json()
            + '\n\nTell the user (do not invent a workaround):\n'
            + draft.speak
            + '\n\nTheir next step: ' + draft.next_step
        )
