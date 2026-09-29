"""Composio toolkits as CrewAI tools.

Docs: https://docs.composio.dev/docs/providers/crewai
      https://docs.composio.dev/docs/configuring-sessions.md
      https://docs.composio.dev/docs/toolkits

Two session shapes (permission grain = apps; slugs are optional pins):

1. **Whole app** — operation attached the toolkit stub with `action_slugs=None`
   (or no pin list). Session enables the toolkit only; `session.tools()` is
   Composio meta tools (search → execute). The model discovers current action
   slugs at runtime — no 20-tool preload, no stale-slug wipe.

2. **Pins** — operation listed explicit action slugs. Session uses
   `SESSION_PRESET_DIRECT_TOOLS` for those slugs, then re-enables search so
   the agent can still ask for playbooks / missing tools. Stale pins are
   stripped and the session retried (never zero the toolkit for one rename).

Connected accounts are pinned at session create. One session per connection
owner (personal vs shared) — mixing account owners in one session 400s.
"""
import logging
import re

logger = logging.getLogger(__name__)

# Preload ceiling for *pinned* direct tools only. Whole-app sessions do not
# preload actions, so this cap does not apply to them.
MAX_COMPOSIO_TOOLS = 20

# Sentinel in the allowed map: toolkit is open (search), not a pin list.
OPEN_TOOLKIT = None


def build_composio_tools(rows, agent, user=None):
    """CrewAI tools for the Composio toolkit stubs this agent's operations name.

    `rows` are Tool rows with kind=composio; `agent` supplies org/team for the
    permission intersection. Returns [] rather than raising.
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
            logger.info('%s has no usable account for %s; skipping',
                        integration.name, getattr(user, 'email', 'this user'))
            continue

        mode, slugs = _toolkit_access(integration, agent, lane=lane)
        if mode == 'none':
            continue
        if mode == 'open':
            allowed[integration.toolkit_slug] = OPEN_TOOLKIT
        else:
            allowed[integration.toolkit_slug] = list(slugs)
        accounts[integration.toolkit_slug] = [account]
        lanes[integration.toolkit_slug] = lane

    if not allowed:
        return []

    pinned = {k: v for k, v in allowed.items() if v is not OPEN_TOOLKIT}
    total_pins = sum(len(s) for s in pinned.values())
    if total_pins > MAX_COMPOSIO_TOOLS:
        trimmed = _trim(pinned, MAX_COMPOSIO_TOOLS)
        for toolkit in list(allowed):
            if allowed[toolkit] is OPEN_TOOLKIT:
                continue
            if toolkit in trimmed:
                allowed[toolkit] = trimmed[toolkit]
            else:
                del allowed[toolkit]
                accounts.pop(toolkit, None)
                lanes.pop(toolkit, None)
        logger.info(
            'Agent %r has %s pinned Composio tools; passing the first %s',
            agent.slug, total_pins, MAX_COMPOSIO_TOOLS,
        )

    return _session_tools(agent, allowed, accounts, user=user, lanes=lanes)


def _toolkits_for(rows):
    """Tool rows carry the toolkit under `config`, and their slug is
    `composio-<toolkit>` — read the config first and fall back to the slug."""
    found = set()
    for row in rows:
        slug = (row.config or {}).get('toolkit_slug')
        if not slug and row.slug.startswith('composio-'):
            slug = row.slug[len('composio-'):]
        if slug:
            found.add(slug)
    return found


def _toolkit_access(integration, agent, lane='personal'):
    """How this agent may use one toolkit on one connection lane.

    Returns:
      ('open', None)   — whole app via search (action_slugs is null)
      ('pinned', list) — only these action slugs
      ('none', None)   — no operation / team grant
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
        return 'none', None

    stub = Tool.objects.filter(
        org=agent.org, slug=f'composio-{integration.toolkit_slug}',
        kind=Tool.Kind.COMPOSIO, is_active=True,
    ).first()
    if stub is None:
        return 'none', None

    links = list(OperationTool.objects.filter(
        operation__agent=agent, operation__is_enabled=True,
        tool=stub, is_enabled=True,
    ))
    if not links:
        return 'none', None

    # Any null action_slugs → whole app. If the org disabled some catalogue
    # rows, pin the allowed set so search cannot surface those.
    if any(link.action_slugs is None for link in links):
        if integration.tools.filter(lane=lane, is_enabled=False).exists():
            return 'pinned', team_slugs
        return 'open', None

    team_set = set(team_slugs)
    ordered, seen = [], set()
    for link in links:
        for slug in (link.action_slugs or []):
            if slug in team_set and slug not in seen:
                ordered.append(slug)
                seen.add(slug)
    if not ordered:
        return 'none', None
    return 'pinned', ordered


def _account_for(integration, user):
    """Which connected account this run executes as, and which lane.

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
    """Fair preload cap across pinned toolkits only."""
    trimmed, budget = {}, limit
    per_toolkit = max(1, limit // max(1, len(allowed)))
    for toolkit, slugs in allowed.items():
        take = slugs[:min(per_toolkit, budget)]
        if take:
            trimmed[toolkit] = take
            budget -= len(take)
    return trimmed


def _session_tools(agent, allowed, accounts, *, user=None, lanes=None):
    """Build CrewAI tools via one Composio session per connection owner."""
    from django.conf import settings
    from core.composio import org_user_id, person_user_id
    from tools.models import IntegrationTool

    try:
        from composio import Composio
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
    """Create a Composio session for open and/or pinned toolkits."""
    open_kits = [k for k, v in allowed.items() if v is OPEN_TOOLKIT]
    pinned = {k: list(v) for k, v in allowed.items()
              if v is not OPEN_TOOLKIT and v}

    tools = []
    if open_kits:
        tools.extend(_create_open_session(
            client, user_id, open_kits, accounts, agent_slug=agent_slug,
        ))
    if pinned:
        tools.extend(_create_pinned_session(
            client, user_id, pinned, accounts, agent_slug=agent_slug,
        ))
    return tools


def _create_open_session(client, user_id, toolkits, accounts, *, agent_slug):
    """Toolkit-scoped session: meta tools + search; no action preload.

    Tries all kits in one session first. If Composio rejects a connected
    account (stale ca_ after a DB wipe / user-id change), retry per toolkit
    so one bad app does not wipe Gmail when Slack is the offender.
    """
    kits = [k for k in toolkits if k in accounts]
    if not kits:
        return []
    try:
        session = client.sessions.create(
            user_id=user_id,
            toolkits={'enable': kits},
            connected_accounts={k: accounts[k] for k in kits},
            manage_connections=False,
        )
        return list(session.tools())
    except Exception as exc:
        if len(kits) == 1 or not _is_account_mismatch(exc):
            logger.exception(
                'Building open Composio session for agent %r (user_id=%s, '
                'toolkits=%s) failed',
                agent_slug, user_id, kits,
            )
            return []
        logger.warning(
            'Open Composio session for agent %r rejected accounts for %s; '
            'retrying each toolkit alone',
            agent_slug, kits,
            exc_info=True,
        )

    tools = []
    for kit in kits:
        try:
            session = client.sessions.create(
                user_id=user_id,
                toolkits={'enable': [kit]},
                connected_accounts={kit: accounts[kit]},
                manage_connections=False,
            )
            tools.extend(session.tools())
        except Exception:
            logger.exception(
                'Open Composio session for agent %r toolkit %r (user_id=%s) '
                'failed — reconnect that app',
                agent_slug, kit, user_id,
            )
    return tools


def _is_account_mismatch(exc) -> bool:
    """True when Composio says a connected_account_id is not for this user."""
    text = str(exc) or ''
    return (
        'Could not find connected account' in text
        or 'belonging to user' in text
    )


def _create_pinned_session(client, user_id, allowed, accounts, *, agent_slug):
    """Direct-tools session for explicit pins; search re-enabled; stale retry."""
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
                manage_connections=False,
            )
        except Exception as exc:
            bad = _invalid_slugs_from_error(exc)
            if not bad or not _drop_slugs(pending, bad):
                logger.exception(
                    'Building pinned Composio tools for agent %r (user_id=%s, '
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

        try:
            session.update(search={'enable': True})
        except Exception:
            logger.warning(
                'Could not re-enable Composio search for agent %r; '
                'running with pinned tools only',
                agent_slug,
                exc_info=True,
            )
        return list(session.tools())

    return []


def _invalid_slugs_from_error(exc):
    """Slugs Composio named in an 'Invalid tool slugs…' 400, if any."""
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
