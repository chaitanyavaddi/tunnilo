"""Composio toolkits as CrewAI tools.

Docs: https://docs.composio.dev/docs/providers/crewai

Three things here are easy to get wrong, and all three were:

1. `session.tools()` returns **meta** tools by default — COMPOSIO_SEARCH_TOOLS
   and friends — not GMAIL_SEND_EMAIL. The agent is meant to discover app
   tools at runtime through search. That is not what we want: the org admin
   has already chosen exactly which actions are allowed, and rediscovering
   them would let an agent reach past that list. `SESSION_PRESET_DIRECT_TOOLS`
   turns the preset off and returns precisely the slugs we name.

2. The account to execute with is not a per-call argument in session mode. It
   is pinned at session creation with `connected_accounts`. Left unpinned,
   Composio picks the *most recently connected* account for the toolkit, which
   is a coin flip once anyone connects a second one.

3. One session, not one per toolkit. A session is a remote object; making
   three of them to build three tools is three round trips before the agent
   has said anything.
"""
import logging

logger = logging.getLogger(__name__)

# Composio's own guidance for a preloaded set. Well past this an agent starts
# choosing badly, and the payload stops being free.
MAX_COMPOSIO_TOOLS = 20


def build_composio_tools(rows, agent, user=None):
    """CrewAI tools for the Composio Tool rows this agent's operations name.

    `rows` are Tool rows with kind=composio; `agent` supplies the org and the
    team, which is what makes the answer a permission decision rather than a
    lookup. Returns [] rather than raising — an agent with one fewer tool is a
    worse agent, an agent whose construction threw is no agent at all.
    """
    from tools.models import Integration

    wanted = _toolkits_for(rows)
    if not wanted:
        return []

    integrations = list(
        Integration.objects
        .filter(org=agent.org, toolkit_slug__in=wanted,
                status=Integration.Status.CONNECTED)
        .prefetch_related('tools', 'tools__team_policies', 'teams',
                          'personal_connections')
    )
    if not integrations:
        logger.info('Agent %r names Composio toolkits %s but none are connected',
                    agent.slug, sorted(wanted))
        return []

    allowed, accounts = {}, {}
    for integration in integrations:
        account = _account_for(integration, user)
        if account is None:
            # Personal-mode app that this person has not connected. Skipping
            # is the honest outcome: running it as somebody else's account
            # would be worse than not running it.
            logger.info('%s is personal and %s has not connected it; skipping',
                        integration.name, getattr(user, 'email', 'this user'))
            continue

        slugs = _allowed_slugs(integration, agent)
        if not slugs:
            continue
        allowed[integration.toolkit_slug] = slugs
        accounts[integration.toolkit_slug] = [account]

    if not allowed:
        return []

    total = sum(len(s) for s in allowed.values())
    if total > MAX_COMPOSIO_TOOLS:
        allowed = _trim(allowed, MAX_COMPOSIO_TOOLS)
        logger.info('Agent %r may use %s Composio tools; passing the first %s',
                    agent.slug, total, MAX_COMPOSIO_TOOLS)

    return _session_tools(agent, allowed, accounts)


def _toolkits_for(rows):
    """Tool rows carry the toolkit under `config`, and their slug is
    `composio-<toolkit>` — read the config first and fall back to the slug, so
    a row written before the config existed still resolves."""
    found = set()
    for row in rows:
        slug = (row.config or {}).get('toolkit_slug')
        if not slug and row.slug.startswith('composio-'):
            slug = row.slug[len('composio-'):]
        if slug:
            found.add(slug)
    return found


def _allowed_slugs(integration, agent):
    """The three-layer answer, as action slugs.

    Organization decides which tools exist, the team may turn some of them off
    again, and what is left is what this agent is handed. Nothing downstream
    re-checks it, so anything that survives here is callable.
    """
    from tools.integrations import IntegrationService

    slugs = []
    for tool in integration.tools.all():
        if not tool.is_enabled:
            continue
        grant = IntegrationService.resolve(tool, team=agent.team)
        if grant.allowed:
            slugs.append(tool.slug)
    return slugs


def _account_for(integration, user):
    """Which connected account this run executes as, or None if there isn't
    one. Shared apps use the org's; personal apps use the requester's own."""
    from tools.models import Integration

    if integration.mode == Integration.Mode.SHARED:
        return integration.connected_account_id or None
    if user is None:
        return None
    connection = next((c for c in integration.personal_connections.all()
                       if c.user_id == user.pk), None)
    return connection.connected_account_id if connection else None


def _trim(allowed, limit):
    """Keep the cap fair across toolkits rather than letting the first one with
    874 actions crowd out the rest."""
    trimmed, budget = {}, limit
    per_toolkit = max(1, limit // max(1, len(allowed)))
    for toolkit, slugs in allowed.items():
        take = slugs[:min(per_toolkit, budget)]
        if take:
            trimmed[toolkit] = take
            budget -= len(take)
    return trimmed


def _session_tools(agent, allowed, accounts):
    from django.conf import settings

    try:
        from composio import SESSION_PRESET_DIRECT_TOOLS, Composio
        from composio_crewai import CrewAIProvider
    except ImportError:
        logger.warning('composio / composio_crewai is not installed; '
                       'Composio tools are unavailable on this deployment')
        return []

    try:
        client = Composio(api_key=settings.COMPOSIO_API_KEY,
                          provider=CrewAIProvider())
        session = client.sessions.create(
            user_id=f'org-{agent.org.subdomain}',
            toolkits=list(allowed),
            tools={k: {'enable': v} for k, v in allowed.items()},
            connected_accounts=accounts,
            session_preset=SESSION_PRESET_DIRECT_TOOLS,
            # Our own screens do the connecting. Composio's in-chat prompts are
            # for an agent driving its own onboarding, and we never want a test
            # chat asking someone to authorize Gmail.
            manage_connections=False,
        )
        return list(session.tools())
    except Exception:
        logger.exception('Building Composio tools for agent %r failed', agent.slug)
        return []
