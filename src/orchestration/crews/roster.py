"""Who a team manager brings to the table.

Routing is judged against what each team is *for*, so the roster is assembled
per team rather than as one org-wide list: a team manager that cannot say
which of these are its own has nothing useful to be asked about.

There are no groups here any more. A routing decision names agents — one, or
several with coordination notes — and that is the whole vocabulary.
"""
import re

from agents.models import Agent

# Whoever the requester named themselves — "@scout take this". Slack's own
# markup is already unwound by the time the text gets here
# (channels.connections.slack.translator), so what is left is what the person
# typed.
#
# The lookbehind is what keeps an email address out of it: in
# "forward it to finance@scout.test" the @ is part of an address, not somebody
# being asked, and without this the mail domain would route the request.
HINT = re.compile(r'(?<![\w.@#-])[@#]([a-z0-9][a-z0-9_-]{1,63})', re.IGNORECASE)


class Targets:
    """Every agent a routing decision is allowed to name, by id.

    Deliberately a closed book. A model asked to pick from a roster will
    occasionally return an id that was never on it, and resolving against
    anything wider would hand the work to an agent on another team.
    """

    def __init__(self):
        self._agents = {}

    def add_agents(self, agents) -> 'Targets':
        self._agents.update({a.pk: a for a in agents})
        return self

    @property
    def agents(self) -> list:
        return list(self._agents.values())

    def __bool__(self) -> bool:
        return bool(self._agents)

    def resolve(self, target_id):
        """One agent by id, or None if it was never on the roster."""
        try:
            return self._agents.get(int(target_id))
        except (TypeError, ValueError):
            return None

    def resolve_all(self, target_ids) -> list:
        """Several, in the order the decision gave them, unknown ids dropped.

        Order matters: it is the order the execution crew is told about them,
        and a coordination note like "draft it, then have legal check it" only
        means something against a stable list.
        """
        seen, agents = set(), []
        for target_id in target_ids or ():
            agent = self.resolve(target_id)
            if agent is not None and agent.pk not in seen:
                seen.add(agent.pk)
                agents.append(agent)
        return agents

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
        for agent in self.agents:
            if agent.slug.lower() in names or agent.name.lower() in names:
                return agent
        return None


class TeamRoster:
    """One team's own agents, as its manager would describe them."""

    def __init__(self, team, agents):
        self.team = team
        self.agents = agents

    def as_text(self) -> str:
        lines = [f'### {self.team.name}']
        if self.agents:
            lines.append('Agents:')
            lines += [f'- id={a.pk}: {a.name} — {a.role or "no role set"}. Goal: {a.goal}'
                      for a in self.agents]
        else:
            lines.append('(nobody on this team is available for new work)')
        return '\n'.join(lines)


class Rosters:
    """Every team the requester sits under."""

    def __init__(self, teams):
        self.teams = teams

    @classmethod
    def assemble(cls, org, teams, user=None) -> 'Rosters':
        return cls(teams=[
            TeamRoster(team, list(
                Agent.objects.assignable(org=org, team=team).select_related('team')))
            for team in teams
        ])

    def targets(self) -> Targets:
        targets = Targets()
        for roster in self.teams:
            targets.add_agents(roster.agents)
        return targets

    def as_text(self) -> str:
        return '\n\n'.join(roster.as_text() for roster in self.teams)
