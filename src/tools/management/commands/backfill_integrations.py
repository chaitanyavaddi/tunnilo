"""Carry the old per-org ComposioConnection rows into Integration.

The previous model kept a connected toolkit as one ComposioConnection plus a
mirrored Tool whose `config['enabled_actions']` was a JSON list of slugs. That
list is where the org's choices live, so it is read across rather than
discarded — an org that had already picked four Gmail actions keeps them.

Idempotent: safe to run again after adding a toolkit, and it never downgrades
a tool an admin has since enabled by hand.
"""
from django.core.management.base import BaseCommand

from tools.integrations import IntegrationService
from tools.models import ComposioConnection, Integration, Tool


class Command(BaseCommand):
    help = 'Create Integration rows from existing ComposioConnection rows.'

    def handle(self, *args, **options):
        for connection in ComposioConnection.objects.select_related('org'):
            org, slug = connection.org, connection.toolkit_slug

            integration = IntegrationService.create(org, None, slug)
            if connection.is_active:
                IntegrationService.mark_connected(
                    integration, connection.connected_account_id, lane='shared')
                IntegrationService.enable_shared(integration)

            legacy = Tool.objects.filter(
                org=org, kind=Tool.Kind.COMPOSIO, slug=f'composio-{slug}').first()
            chosen = set((legacy.config or {}).get('enabled_actions', [])) if legacy else set()
            if chosen:
                integration.tools.filter(slug__in=chosen).update(is_enabled=True)

            self.stdout.write(self.style.SUCCESS(
                f'{org.subdomain} · {integration.name}: '
                f'{integration.tools.count()} tools, {len(chosen)} carried over'))
