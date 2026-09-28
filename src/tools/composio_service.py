"""Composio: an org's Gmail/Slack/GitHub (etc.) as tools an operation can use.

One connection per org per toolkit, not one per Django user — connecting
Gmail here means the org's own Gmail account, the one every operation's tool
card already shares, not a private connection each person has to make again.
That is also why the Composio session's `user_id` is the org's subdomain
rather than a person's id.

The app owns its own connect UI (the "+ Add tool" picker), so sessions are
created with `manage_connections=False` — Composio's in-chat connection
prompts are for an agent driving its own onboarding, and we never want an
agent's test chat asking a person to authorize Gmail on our behalf.
"""
from django.conf import settings

from tools.models import ComposioConnection, Tool


def _client():
    from composio import Composio
    return Composio()


def _user_id(org) -> str:
    return f'org-{org.subdomain}'


class ComposioService:
    @staticmethod
    def available_toolkits(org):
        """Every toolkit this project has enabled (settings.COMPOSIO_TOOLKITS),
        each with this org's connection state — what the "+ Add tool" picker
        lists, connected or not."""
        connections = {c.toolkit_slug: c for c in
                       ComposioConnection.objects.filter(org=org, toolkit_slug__in=settings.COMPOSIO_TOOLKITS)}
        rows = []
        for toolkit in _client().toolkits.get_many(list(settings.COMPOSIO_TOOLKITS)):
            connection = connections.get(toolkit.slug)
            rows.append({
                'slug': toolkit.slug,
                'name': toolkit.name,
                'connected': bool(connection and connection.is_active),
            })
        return rows

    @staticmethod
    def start_connect(org, toolkit_slug: str, callback_url: str) -> str:
        """Kicks off OAuth for one toolkit. Returns the Connect Link the
        browser is sent to; Composio redirects back to `callback_url` with
        `?status=` and `?connected_account_id=` once the person finishes."""
        session = _client().sessions.create(user_id=_user_id(org), manage_connections=False)
        connection_request = session.authorize(toolkit_slug, callback_url=callback_url)
        return connection_request.redirect_url

    @staticmethod
    def complete_connect(org, user, toolkit_slug: str, connected_account_id: str) -> Tool:
        """Records the connection and gives the toolkit its Tool row — the
        same row every operation attaches through OperationTool, so a
        connected toolkit shows up exactly like any other tool without a
        second attachment mechanism."""
        from django.utils import timezone

        ComposioConnection.objects.update_or_create(
            org=org, toolkit_slug=toolkit_slug,
            defaults={
                'connected_account_id': connected_account_id,
                'is_active': True,
                'connected_at': timezone.now(),
            },
        )
        toolkit_name = next(
            (t.name for t in _client().toolkits.get_many([toolkit_slug])), toolkit_slug.title())
        tool, created = Tool.objects.update_or_create(
            org=org, slug=f'composio-{toolkit_slug}',
            defaults={
                'kind': Tool.Kind.COMPOSIO,
                'is_active': True,
                'config': {'toolkit_slug': toolkit_slug, 'enabled_actions': []},
            },
        )
        if created:
            tool.name = toolkit_name
            tool.description = f'{toolkit_name}, connected through Composio.'
            tool.created_by = user
            tool.save(update_fields=['name', 'description', 'created_by', 'updated_at'])
        return tool

    @staticmethod
    def list_actions(toolkit_slug: str) -> list:
        """Every action Composio exposes for one toolkit — what the tool
        card's accordion checks on or off. Discovered at runtime rather than
        hardcoded, since a slug or an action list guessed ahead of time is
        exactly what the skill that built this integration warned against."""
        tools = _client().tools.get_raw_composio_tools(toolkits=[toolkit_slug])
        return [{'slug': t.slug, 'name': getattr(t, 'name', t.slug),
                 'description': getattr(t, 'description', '') or ''} for t in tools]

    @staticmethod
    def enabled_actions(tool: Tool) -> set:
        return set((tool.config or {}).get('enabled_actions') or [])

    @staticmethod
    def set_action_enabled(tool: Tool, action_slug: str, enabled: bool) -> Tool:
        config = dict(tool.config or {})
        actions = set(config.get('enabled_actions') or [])
        if enabled:
            actions.add(action_slug)
        else:
            actions.discard(action_slug)
        config['enabled_actions'] = sorted(actions)
        tool.config = config
        tool.save(update_fields=['config', 'updated_at'])
        return tool
