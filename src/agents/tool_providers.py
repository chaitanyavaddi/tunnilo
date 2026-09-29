"""Extra CrewAI tools for agent test chats — registered on TurnToolRegistry."""
from chats.services import TurnToolProvider


class AccessRequestToolProvider(TurnToolProvider):
    """Draft tool-permission requests when Composio guidance names a blocked action."""

    def tools_for(self, chat, agent):
        if agent is None:
            return []
        from agents.access_tools import RequestToolAccessTool
        return [RequestToolAccessTool(
            org_id=agent.org_id,
            team_id=agent.team_id,
            agent_id=agent.pk,
            user_id=getattr(chat.created_by, 'pk', None) if chat else None,
        )]
