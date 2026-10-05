from dataclasses import dataclass, field

from knowledge.access import Scope
from knowledge.models import KnowledgeSource
from teams.models import Team

Level = KnowledgeSource.Level
Availability = KnowledgeSource.Availability

ORG = 'org'


@dataclass
class ScopeForm:
    """Where a document goes and who may use it, read off a form.

    `destination` is "org" or a team's pk. Team ids come from the request, so
    every one is checked to belong to this org — a posted id is whatever the
    form said, not whatever exists.
    """
    destination: str
    availability: str = Availability.ALL
    team_ids: list = field(default_factory=list)
    error: str = ''

    @classmethod
    def from_post(cls, request) -> 'ScopeForm':
        POST = request.POST
        return cls(
            destination=POST.get('destination', '').strip(),
            availability=POST.get('availability', Availability.ALL).strip(),
            team_ids=[t for t in POST.getlist('teams') if t.isdigit()],
        )

    def resolve(self, org):
        """(Scope, target) — target is the Org or Team the person must be
        allowed to add to — or (None, None) with `error` set."""
        if self.destination == ORG:
            if self.availability not in Availability.values:
                self.error = 'Choose who can use this file.'
                return None, None
            teams = frozenset(Team.objects.filter(
                org=org, pk__in=self.team_ids).values_list('pk', flat=True))
            if self.availability == Availability.SELECTED and not teams:
                self.error = 'Pick at least one team, or make it available to all teams.'
                return None, None
            return Scope(level=Level.ORG, availability=self.availability, team_ids=teams), org

        team = Team.objects.filter(org=org, pk=self.destination).first() \
            if self.destination.isdigit() else None
        if team is None:
            self.error = 'Choose a library to put this in.'
            return None, None
        return Scope(level=Level.TEAM, team_id=team.pk), team


def permission_for(target) -> str:
    return ('knowledge.add_to_org_library' if not isinstance(target, Team)
            else 'knowledge.add_to_team_library')
