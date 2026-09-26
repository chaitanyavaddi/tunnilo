from events.commands import Subscriber
from provisioning.defaults import PlatformDefaults
from teams.models import Team


class TeamProvisionSubscriber(Subscriber):
    """Gives a new team its manager agent.

    The team app publishes that a team exists; deciding that a team needs an
    agent with a playbook is this app's call, not an entity app's.
    """

    def handle(self, envelope):
        team = Team.objects.filter(pk=envelope.payload.get('team_id')).select_related('org').first()
        if team is not None:
            PlatformDefaults.team_manager(team)
