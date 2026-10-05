"""Who may use a library file — the one place that answers it.

Three levels, the same shape integrations already have:

* org   — the org library. Every team, or only the teams the admin selected.
* team  — that team's library. Any of the team's agents.
* agent — uploaded from one operation and kept there. Only that agent.

There is deliberately no "just me" level. A file's real audience is whoever can
talk to the agent that reads it, so a private flag on a file attached to a
team's agent would be a promise the agent breaks the first time someone else
asks it a question. Personal files belong on a task, not in a library.

Availability is checked when a file is attached and again at run time, so an
admin narrowing a file is not undone by links that already exist. Narrowing is
refused while operations outside the new scope still use the file
(`ScopeBlocked`): the person changing it removes those links first.
"""
from dataclasses import dataclass

from django.db.models import Q

from knowledge.models import KnowledgeSource

Level = KnowledgeSource.Level
Availability = KnowledgeSource.Availability


def _usable_by_team(team) -> Q:
    return (
        Q(level=Level.ORG, availability=Availability.ALL)
        | Q(level=Level.ORG, availability=Availability.SELECTED, teams=team)
        | Q(level=Level.TEAM, team=team)
    )


@dataclass(frozen=True)
class Scope:
    """A level and its owner, as a value — what a file is, or is about to be."""
    level: str
    team_id: int = None
    agent_id: int = None
    availability: str = Availability.ALL
    team_ids: frozenset = frozenset()

    @classmethod
    def of(cls, source) -> 'Scope':
        return cls(
            level=source.level, team_id=source.team_id, agent_id=source.agent_id,
            availability=source.availability,
            team_ids=frozenset(source.teams.values_list('pk', flat=True))
            if source.pk else frozenset(),
        )

    def covers(self, agent) -> bool:
        if self.level == Level.AGENT:
            return self.agent_id == agent.pk
        if self.level == Level.TEAM:
            return self.team_id == agent.team_id
        if self.availability == Availability.ALL:
            return True
        return agent.team_id in self.team_ids


class ScopeBlocked(Exception):
    """A change would take a file away from operations still using it."""

    def __init__(self, operations):
        self.operations = list(operations)
        names = ', '.join(f'{op.agent.name} › {op.name}' for op in self.operations)
        super().__init__(f'Still used by {names}. Remove it there first.')


class LibraryAccess:

    @staticmethod
    def for_agent(agent):
        """Every active file this agent may use."""
        return (KnowledgeSource.objects
                .filter(org_id=agent.org_id, is_active=True)
                .exclude(status=KnowledgeSource.Status.DRAFT)
                .filter(_usable_by_team(agent.team_id) | Q(level=Level.AGENT, agent=agent))
                .distinct())

    @staticmethod
    def for_team(team):
        """The team's library as its members see it: their own files plus the
        org files made available to them. Agent-only files are not listed —
        they live on the operation that uploaded them."""
        return (KnowledgeSource.objects
                .filter(org_id=team.org_id, is_active=True)
                .exclude(status=KnowledgeSource.Status.DRAFT)
                .filter(_usable_by_team(team))
                .distinct())

    @staticmethod
    def can_use(source, agent) -> bool:
        return (source.org_id == agent.org_id and source.is_active
                and source.status != KnowledgeSource.Status.DRAFT
                and Scope.of(source).covers(agent))

    @staticmethod
    def stranded_by(source, scope: Scope):
        """Operations that use `source` and would lose it under `scope`."""
        links = (source.source_operations
                 .select_related('operation__agent')
                 .order_by('operation__agent__name', 'operation__name'))
        return [link.operation for link in links if not scope.covers(link.operation.agent)]

    @staticmethod
    def check_rescope(source, scope: Scope) -> None:
        stranded = LibraryAccess.stranded_by(source, scope)
        if stranded:
            raise ScopeBlocked(stranded)

    @staticmethod
    def check_delete(source) -> None:
        operations = [link.operation for link in
                      source.source_operations.select_related('operation__agent')]
        if operations:
            raise ScopeBlocked(operations)
