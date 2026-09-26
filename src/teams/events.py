from events.commands import Envelope, EventBus, EventType


class TeamEvents:
    @staticmethod
    def created(team, actor=None):
        return EventBus.publish(Envelope.of(
            EventType.TEAM_CREATED, team.org,
            summary=f'Team "{team.name}" created',
            actor=actor or team.created_by,
            team_id=team.pk, name=team.name, slug=team.slug,
        ))
