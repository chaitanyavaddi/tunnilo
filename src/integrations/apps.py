from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'integrations'
    verbose_name = 'Integrations'

    def ready(self):
        # Models still live in `tools` until the table-move migration lands;
        # this app owns the service layer and the enable/connect product surface.
        pass
