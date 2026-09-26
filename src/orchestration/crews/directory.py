"""Who works here, written down for a crew to read.

The routing roster answers "who should take this one request", so it is scoped
to the requester's own teams and says only enough to choose between them. This
answers "what is this place" — every team, every agent, what each is for and
who made it — which is a different question and a much wider one.

Kept apart from Rosters for that reason: they are read by different crews, at
different moments, and they would drift the moment one of them grew a field the
other did not want.
"""
from agents.models import Agent, AgentGroup
from teams.models import Team

# A directory is for orienting somebody, not for auditing. Past this many an
# agent list stops being read and starts being skipped, and the crew is told
# to name a handful anyway.
AGENTS_PER_TEAM = 12


class AgentIntroduction:
    """What one agent says when it introduces itself.

    Built from the agent's own row rather than written by a model. The facts
    are already exact — its role, its goal, who made it — so asking an LLM to
    restate them buys nothing but variance, a delay per agent, and the chance
    of a confident invention. What makes an introduction good is what somebody
    wrote in the agent's role and goal, which is where it should be edited.
    """

    @staticmethod
    def of(agent) -> str:
        opening = ' '.join(part for part in (
            f'{agent.role}.' if agent.role else '',
            f'{agent.goal.rstrip(".")}.' if agent.goal else '',
        ) if part).strip()
        made_by = (agent.owner.name or agent.owner.email) if agent.owner_id else None
        lines = [opening or 'No role or goal set yet.']
        if made_by:
            lines.append(f'Created by {made_by}.')
        return '\n'.join(lines)


class OrgDirectory:
    """Every team, and what is on it."""

    def __init__(self, org):
        self.org = org

    def teams(self):
        return Team.objects.filter(org=self.org).order_by('pk')

    def agents_by_team(self):
        """(team, its agents) in team order — what a roll-call walks."""
        return [(team, self._agents(team)) for team in self.teams()]

    def _agents(self, team):
        return list(Agent.objects.assignable(org=self.org, team=team)
                    .filter(status=Agent.Status.ACTIVE)
                    .select_related('owner').prefetch_related('operations')
                    .order_by('name')[:AGENTS_PER_TEAM])

    def as_text(self) -> str:
        blocks = [self._team(team) for team in self.teams()]
        people = self._people()
        if people:
            blocks.append(people)
        return '\n\n'.join(b for b in blocks if b) or '(this organisation has no teams yet)'

    def _team(self, team) -> str:
        # Active only, not merely `assignable`: that keeps drafts, and a draft
        # is an agent somebody is still writing. Advertising one sends people
        # to an agent that cannot answer them.
        agents = self._agents(team)
        groups = list(AgentGroup.objects.visible().filter(org=self.org, team=team))

        lines = [f'### Team: {team.name}']
        if team.bio:
            lines.append(team.bio)
        if agents:
            lines.append('Agents:')
            lines += [self._agent(agent) for agent in agents]
        if groups:
            lines.append('Groups — a whole roster you can ask at once:')
            lines += [f'- {g.handle}: {g.goal or "no goal set"}' for g in groups]
        if not agents and not groups:
            lines.append('(nothing on this team yet)')
        return '\n'.join(lines)

    def _agent(self, agent) -> str:
        """One agent, in the terms somebody deciding whether to ask it would
        want: what it is for, what it has been taught, and whose it is."""
        parts = [f'- {agent.name} ({agent.role or "no role set"}): {agent.goal or "no goal set"}']
        operations = [op.name for op in agent.operations.all() if op.is_enabled]
        if operations:
            parts.append(f'  Handles: {", ".join(operations)}')
        if agent.owner_id:
            parts.append(f'  Made by {agent.owner.name or agent.owner.email}')
        return '\n'.join(parts)

    def _people(self) -> str:
        """The humans, named but not catalogued — enough for "ask Bo about
        billing" to be sayable, and no more."""
        names = sorted({
            member.user.name or member.user.email
            for team in self.teams()
            for member in team.members.select_related("user")
        })
        return f'### People here\n{", ".join(names)}' if names else ''
