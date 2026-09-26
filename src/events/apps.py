from django.apps import AppConfig


class EventsConfig(AppConfig):
    name = 'events'

    def ready(self):
        from events.bus import EventBus
        from events.recorder import EventRecorder

        EventBus.subscribe(EventRecorder())
