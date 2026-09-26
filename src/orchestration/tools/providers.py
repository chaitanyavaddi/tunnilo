from agents.constants import is_task_manager, is_team_manager
from chats.services import TurnToolProvider
from orchestration.tools.manager_tools import (
    AssignTaskToAgentTool, CreateTaskTool, GetTeamRosterTool,
    GetUserIdentityTool,
)
from orchestration.tools.task_tools import CloseTaskTool, ReopenTaskTool


class TaskToolProvider(TurnToolProvider):
    """What an agent can do about the ticket it is answering in."""

    def tools_for(self, chat, agent) -> list:
        task = getattr(chat, 'task', None)
        if task is None:
            return []
        return [CloseTaskTool(task_id=task.pk), ReopenTaskTool(task_id=task.pk)]


class ManagerToolProvider(TurnToolProvider):
    """What the platform's own managers can do in any conversation.

    Same abilities they use while routing a request automatically — there is
    no reason a person talking to the Task Manager directly should get a less
    capable version of it.
    """

    def tools_for(self, chat, agent) -> list:
        if agent is None or not agent.is_internal:
            return []
        if is_task_manager(agent):
            return [
                CreateTaskTool(org_id=chat.org_id, requester_id=chat.created_by_id),
                GetUserIdentityTool(org_id=chat.org_id),
                GetTeamRosterTool(team_id=agent.team_id),
            ]
        if is_team_manager(agent):
            return [
                GetTeamRosterTool(team_id=agent.team_id),
                AssignTaskToAgentTool(team_id=agent.team_id),
            ]
        return []
