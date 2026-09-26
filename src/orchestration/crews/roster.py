"""Who a team manager brings to the table.

Routing is judged against what each team is *for*, so the roster is assembled
per team rather than as one org-wide list: a team manager that cannot say
which of these are its own has nothing useful to be asked about.
"""
import re

from agents.groups import AgentGroupService
from agents.models import Agent

# Whoever the requester named themselves — "#research, can you look at this",
# "@scout take this". Slack's own markup is already unwound by the time the
# text gets here (channels.connections.slack.translator), so what is left is
# what the person typed.
#
# The lookbehind is what keeps an email address out of it: in
# "forward it to finance@scout.test" the @ is part of an address, not somebody
# being asked, and without this the mail domain would route the request.
HINT = re.compile(r'(?<![\w.@#-])[@#]([a-z0-9][a-z0-9_-]{1,63})', re.IGNORECASE)


class Targets:
    """Everything a routing decision is allowed to name, by id.

    Both books in one place so a decision naming a group id while saying
    "agent" — which models do — still resolves to the thing it meant.
    """

    def __init__(self):
        self._agents = {}
        self._groups = {}

    def add_agents(self, agents) -> 'Targets':
        self._agents.update({a.pk: a for a in agents})
        return self

    def add_groups(self, groups) -> 'Targets':
        self._groups.update({g.pk: g for g in groups})
        return self

    @property
    def agents(self) -> list:
        return list(self._agents.values())

    @property
    def groups(self) -> list:
        return list(self._groups.values())

    def __bool__(self) -> bool:
        return bool(self._agents or self._groups)

    def resolve(self, kind: str, target_id):
        if kind == 'group':
            return self._groups.get(target_id) or self._agents.get(target_id)
        return self._agents.get(target_id) or self._groups.get(target_id)

    def named(self, text: str):
        """Whoever the requester asked for by name, or None.

        Worth trying before a crew kickoff for two reasons: it is what the
        person actually wants, and a routing decision they already made costs
        nothing to honour. Only exact matches count — guessing at a near-miss
        would silently hand work to the wrong agent, which is worse than
        asking the managers.
        """
        names = {hint.lower() for hint in HINT.findall(text or '')}
        if not names:
            return None
        for group in self.groups:
            if group.slug.lower() in names or group.name.lower() in names:
                return group
        for agent in self.agents:
            if agent.slug.lower() in names or agent.name.lower() in names:
                return agent
        return None


class TeamRoster:
    """One team's own agents and channels, as its manager would describe them."""

    def __init__(self, team, agents, groups):
        self.team = team
        self.agents = agents
        self.groups = groups

    def as_text(self) -> str:
        lines = [f'### {self.team.name}']
        if self.agents:
            lines.append('Agents:')
            lines += [f'- id={a.pk}: {a.name} — {a.role or "no role set"}. Goal: {a.goal}'
                      for a in self.agents]
        if self.groups:
            lines.append('Groups (a whole roster, for work that needs several agents):')
            lines += [f'- id={g.pk}: {g.handle} — {g.goal or "no goal set"}'
                      for g in self.groups]
        if not self.agents and not self.groups:
            lines.append('(nobody on this team is available for new work)')
        return '\n'.join(lines)


class Rosters:
    """Every team the requester sits under, and the groups outside them."""

    def __init__(self, teams, elsewhere):
        self.teams = teams
        self.elsewhere = elsewhere

    @classmethod
    def assemble(cls, org, teams, user) -> 'Rosters':
        visible = list(AgentGroupService.visible_to(user, org))
        covered = {team.pk for team in teams}
        return cls(
            teams=[
                TeamRoster(
                    team,
                    list(Agent.objects.assignable(org=org, team=team).select_related('team')),
                    [g for g in visible if g.team_id == team.pk],
                )
                for team in teams
            ],
            elsewhere=[g for g in visible if g.team_id not in covered],
        )

    def targets(self) -> Targets:
        targets = Targets()
        for roster in self.teams:
            targets.add_agents(roster.agents).add_groups(roster.groups)
        return targets.add_groups(self.elsewhere)

    def as_text(self) -> str:
        blocks = [roster.as_text() for roster in self.teams]
        if self.elsewhere:
            blocks.append('### Groups outside those teams\n' + '\n'.join(
                f'- id={g.pk}: {g.handle} — {g.goal or "no goal set"}'
                for g in self.elsewhere))
        return '\n\n'.join(blocks)
