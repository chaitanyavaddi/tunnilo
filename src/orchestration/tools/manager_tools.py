"""Tools for the platform's own manager agents.

The Task Manager and each team's manager get real tool-calling ability
whenever a human talks to them directly, not just while a request is being
routed. See orchestration.tools.providers for how they get attached.
"""
from typing import Optional, Type

from crewai.tools import BaseTool
from django.contrib.auth import get_user_model
from pydantic import BaseModel, Field

from agents.models import Agent, AgentGroup
from orgs.models import OrgMember, Organization
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService
from teams.models import Team, TeamMember


class CreateTaskInput(BaseModel):
    title: str = Field(..., description='Short title for the new task.')
    description: str = Field(..., description='What needs to be done, in full.')


class CreateTaskTool(BaseTool):
    name: str = 'Create a task'
    description: str = (
        "Log a new task for this org — from a direct message, a Slack "
        "mention, or any other channel. It is routed to whoever's best suited "
        "automatically; only call this once you have enough of the ask to log."
    )
    args_schema: Type[BaseModel] = CreateTaskInput
    org_id: int
    requester_id: Optional[int] = None

    def _run(self, title: str, description: str) -> str:
        if not self.requester_id:
            return "Couldn't create the task: no requester on file for this conversation."
        user = get_user_model().objects.filter(pk=self.requester_id).first()
        if user is None:
            return "Couldn't create the task: requester no longer exists."

        org = Organization.objects.get(pk=self.org_id)
        membership = TeamMember.objects.filter(team__org=org, user=user).select_related('team').first()
        task = TunnelTaskService.create_ticket(
            org, membership.team if membership else None, user, title, description)
        return f'Created {task.ref} — "{task.title}". It is being routed now.'


class GetUserIdentityInput(BaseModel):
    email: str = Field(..., description="The person's email address.")


class GetUserIdentityTool(BaseTool):
    name: str = 'Get user identity'
    description: str = (
        "Look up which org and team(s) a person belongs to, and their role "
        "on each, by email. Use this before routing or assigning work to "
        "someone you don't already have context on."
    )
    args_schema: Type[BaseModel] = GetUserIdentityInput
    org_id: int

    def _run(self, email: str) -> str:
        user = get_user_model().objects.filter(email__iexact=email).first()
        if user is None:
            return f'No user found for {email}.'
        membership = OrgMember.objects.filter(org_id=self.org_id, user=user).first()
        if membership is None:
            return f'{email} is not a member of this org.'
        memberships = TeamMember.objects.filter(team__org_id=self.org_id, user=user).select_related('team')
        if not memberships:
            return f'{email}: org role {membership.role}, on no team yet.'
        team_lines = ', '.join(f'{m.team.name} ({m.role})' for m in memberships)
        return f'{email}: org role {membership.role}. Teams: {team_lines}.'


class GetTeamRosterInput(BaseModel):
    pass


class GetTeamRosterTool(BaseTool):
    name: str = "Get this team's roster"
    description: str = (
        "List everyone on this team — human members, agents and agent groups "
        "— with their roles and goals. Use this before recommending or "
        "assigning who should take a task."
    )
    args_schema: Type[BaseModel] = GetTeamRosterInput
    team_id: int

    def _run(self) -> str:
        team = Team.objects.filter(pk=self.team_id).first()
        if team is None:
            return 'Team not found.'

        members = TeamMember.objects.filter(team=team).select_related('user')
        agents = Agent.objects.assignable(team=team)
        groups = AgentGroup.objects.visible().filter(team=team)

        lines = [f'Team: {team.name}', 'Humans:']
        lines += [f'- {m.user.display_name} ({m.role})' for m in members] or ['- none']
        lines.append('Agents:')
        lines += [f'- id={a.pk}: {a.name} — {a.role or "no role set"}. Goal: {a.goal}' for a in agents] or ['- none']
        lines.append('Groups:')
        lines += [f'- id={g.pk}: {g.handle} — {g.goal or "no goal set"}' for g in groups] or ['- none']
        return '\n'.join(lines)


class AssignTaskInput(BaseModel):
    task_ref: str = Field(..., description='The task\'s reference code, e.g. "TUN014".')
    agent_id: int = Field(..., description="Id of an agent on this team's own roster.")


class AssignTaskToAgentTool(BaseTool):
    name: str = 'Assign task to team agent'
    description: str = (
        "Assign an existing task directly to one of this team's own agents. "
        "Only use an agent_id from this team's own roster (see the roster "
        "tool) — never another team's agent."
    )
    args_schema: Type[BaseModel] = AssignTaskInput
    team_id: int

    def _run(self, task_ref: str, agent_id: int) -> str:
        agent = Agent.objects.visible().filter(pk=agent_id, team_id=self.team_id).first()
        if agent is None:
            return "That agent isn't on this team's roster."
        task = TunnelTask.objects.filter(team_id=self.team_id, ref=task_ref).first()
        if task is None:
            return f'No task {task_ref} found for this team.'
        TunnelTaskService.route_to_agent(task, agent)
        return f'{task.ref} assigned to {agent.name}.'
