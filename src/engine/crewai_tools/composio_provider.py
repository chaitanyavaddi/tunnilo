"""Composio toolkits as CrewAI tools.

Docs: https://docs.composio.dev/docs/providers/crewai
      https://docs.composio.dev/docs/configuring-sessions.md

Four things here are easy to get wrong:

1. Default `session.tools()` returns **meta** tools — COMPOSIO_SEARCH_TOOLS
   and friends — not GMAIL_SEND_EMAIL. We use `SESSION_PRESET_DIRECT_TOOLS`
   so the allowlisted actions are preloaded into CrewAI's tool list.

2. That preset also disables search. We re-enable search only
   (`session.update(search={"enable": True})`) so the model can ask Composio
   for playbooks when unsure — without bringing back multi-execute or
   in-chat connection management. Execution still cannot leave the
   `tools={…: {enable: […]}}` allowlist.

3. The account to execute with is not a per-call argument in session mode. It
   is pinned at session creation with `connected_accounts`. Left unpinned,
   Composio picks the *most recently connected* account for the toolkit.

4. One session, not one per toolkit. A session is a remote object; making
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

    allowed, accounts, lanes = {}, {}, {}
    for integration in integrations:
        account, lane = _account_for(integration, user)
        if account is None:
            # Neither personal nor shared credentials available for this run.
            logger.info('%s has no usable account for %s; skipping',
                        integration.name, getattr(user, 'email', 'this user'))
            continue

        slugs = _allowed_slugs(integration, agent, lane=lane)
        if not slugs:
            continue
        allowed[integration.toolkit_slug] = slugs
        accounts[integration.toolkit_slug] = [account]
        lanes[integration.toolkit_slug] = lane

    if not allowed:
        return []

    total = sum(len(s) for s in allowed.values())
    if total > MAX_COMPOSIO_TOOLS:
        allowed = _trim(allowed, MAX_COMPOSIO_TOOLS)
        accounts = {k: accounts[k] for k in allowed}
        lanes = {k: lanes[k] for k in allowed}
        logger.info('Agent %r may use %s Composio tools; passing the first %s',
                    agent.slug, total, MAX_COMPOSIO_TOOLS)

    return _session_tools(agent, allowed, accounts, user=user, lanes=lanes)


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


def _allowed_slugs(integration, agent, lane='personal'):
    """The three-layer answer, as action slugs for one connection lane.

    Organization decides which tools exist on that lane, the team may turn
    some of them off again, and each operation names which of those this
    agent actually gets. The union across enabled operations is what is
    handed to CrewAI — an operation that never picked Gmail never widens
    the agent's Gmail surface.
    """
    from agents.models import OperationTool
    from integrations.service import IntegrationService
    from tools.models import IntegrationTool, Tool

    lane = lane or IntegrationTool.Lane.PERSONAL
    team_slugs = []
    for tool in integration.tools.all():
        if tool.lane != lane or not tool.is_enabled:
            continue
        grant = IntegrationService.resolve(tool, team=agent.team)
        if grant.allowed:
            team_slugs.append(tool.slug)
    if not team_slugs:
        return []

    stub = Tool.objects.filter(
        org=agent.org, slug=f'composio-{integration.toolkit_slug}',
        kind=Tool.Kind.COMPOSIO, is_active=True,
    ).first()
    if stub is None:
        return []

    links = list(OperationTool.objects.filter(
        operation__agent=agent, operation__is_enabled=True,
        tool=stub, is_enabled=True,
    ))
    if not links:
        return []

    # Keep the operation author's order — `_trim` takes from the front, so
    # "list users" only survives the 20-tool cap if it was picked early.
    team_set = set(team_slugs)
    ordered, seen = [], set()
    for link in links:
        if link.action_slugs is None:
            return team_slugs
        for slug in link.action_slugs:
            if slug in team_set and slug not in seen:
                ordered.append(slug)
                seen.add(slug)
    return ordered


def _account_for(integration, user):
    """Which connected account this run executes as, and which option it is.

    Prefer the requester's personal account when personal is on; fall back to
    the org shared account when shared is on. Returns (account_id, lane) or
    (None, None).
    """
    from tools.models import IntegrationTool

    if integration.personal_enabled and user is not None:
        connection = next((c for c in integration.personal_connections.all()
                           if c.user_id == user.pk), None)
        if connection and connection.connected_account_id:
            return connection.connected_account_id, IntegrationTool.Lane.PERSONAL

    if integration.shared_enabled and integration.connected_account_id:
        return integration.connected_account_id, IntegrationTool.Lane.SHARED
    return None, None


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


def _session_tools(agent, allowed, accounts, *, user=None, lanes=None):
    """Build CrewAI tools via one Composio session per connection owner.

    Personal accounts are authorized as `user-<pk>`; shared as `org-<subdomain>`.
    Mixing both in a single session 400s — Composio requires the connected
    account IDs to belong to the session's `user_id`.
    """
    from django.conf import settings
    from core.composio import org_user_id, person_user_id
    from tools.models import IntegrationTool

    try:
        from composio import SESSION_PRESET_DIRECT_TOOLS, Composio
        from composio_crewai import CrewAIProvider
    except ImportError:
        logger.warning('composio / composio_crewai is not installed; '
                       'Composio tools are unavailable on this deployment')
        return []

    lanes = lanes or {}
    personal = {k: v for k, v in allowed.items()
                if lanes.get(k) == IntegrationTool.Lane.PERSONAL}
    shared = {k: v for k, v in allowed.items()
              if lanes.get(k) == IntegrationTool.Lane.SHARED}
    # Legacy / unknown lane — treat as shared (old org-scoped accounts).
    leftover = {k: v for k, v in allowed.items()
                if k not in personal and k not in shared}
    shared.update(leftover)

    try:
        client = Composio(api_key=settings.COMPOSIO_API_KEY,
                          provider=CrewAIProvider())
    except Exception:
        logger.exception('Building Composio client for agent %r failed', agent.slug)
        return []

    tools = []
    if personal:
        if user is None:
            logger.warning('Agent %r has personal Composio tools but no user; '
                           'skipping personal toolkits %s',
                           agent.slug, sorted(personal))
        else:
            tools.extend(_create_session(
                client, person_user_id(user), personal, accounts,
                agent_slug=agent.slug,
            ))
    if shared:
        tools.extend(_create_session(
            client, org_user_id(agent.org), shared, accounts,
            agent_slug=agent.slug,
        ))
    return tools


def _create_session(client, user_id, allowed, accounts, *, agent_slug):
    """Build CrewAI tools for one session owner.

    Composio renames/drops action slugs over time. Our DB can still list a
    stale one; `sessions.create` then 400s the *whole* allowlist. Strip the
    invalid slugs and retry so one dead name never zeroes the toolkit.
    """
    from composio import SESSION_PRESET_DIRECT_TOOLS

    pending = {toolkit: list(slugs) for toolkit, slugs in allowed.items() if slugs}
    if not pending:
        return []

    while pending:
        try:
            session = client.sessions.create(
                user_id=user_id,
                toolkits=list(pending),
                tools={k: {'enable': v} for k, v in pending.items()},
                connected_accounts={k: accounts[k] for k in pending},
                session_preset=SESSION_PRESET_DIRECT_TOOLS,
                # Our own screens do the connecting. Composio's in-chat prompts
                # are for an agent driving its own onboarding, and we never
                # want a test chat asking someone to authorize Gmail.
                manage_connections=False,
            )
        except Exception as exc:
            bad = _invalid_slugs_from_error(exc)
            if not bad or not _drop_slugs(pending, bad):
                logger.exception(
                    'Building Composio tools for agent %r (user_id=%s, '
                    'toolkits=%s) failed',
                    agent_slug, user_id, sorted(pending),
                )
                return []
            logger.warning(
                'Composio rejected stale tool slugs for agent %r; '
                'retrying without %s',
                agent_slug, sorted(bad),
            )
            continue

        # DIRECT_TOOLS turns search off. Bring COMPOSIO_SEARCH_TOOLS back so
        # the agent can fetch playbooks at runtime when unsure; keep
        # multi-execute off (still the preset default).
        try:
            session.update(search={'enable': True})
        except Exception:
            logger.warning(
                'Could not re-enable Composio search for agent %r; '
                'running with allowlisted tools only',
                agent_slug,
                exc_info=True,
            )
        return list(session.tools())

    return []


def _invalid_slugs_from_error(exc):
    """Slugs Composio named in an 'Invalid tool slugs…' 400, if any."""
    import re

    text = str(exc) or ''
    match = re.search(
        r'Invalid tool slugs in config\.tools:\s*([^.]+)',
        text,
        re.IGNORECASE,
    )
    if not match:
        return set()
    return {part.strip() for part in match.group(1).split(',') if part.strip()}


def _drop_slugs(allowed, bad):
    """Remove `bad` slugs from `allowed` in place. True if anything changed."""
    changed = False
    for toolkit in list(allowed):
        before = allowed[toolkit]
        after = [slug for slug in before if slug not in bad]
        if after != before:
            changed = True
        if after:
            allowed[toolkit] = after
        else:
            del allowed[toolkit]
    return changed
