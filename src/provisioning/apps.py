from django.apps import AppConfig


class ProvisioningConfig(AppConfig):
    name = 'provisioning'

    def ready(self):
        from events.commands import EventBus, EventType
        from provisioning.subscribers import TeamProvisionSubscriber

        EventBus.subscribe(TeamProvisionSubscriber(), EventType.TEAM_CREATED)
