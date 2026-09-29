"""Composio — the third-party surface our app speaks.

Lives in `core` with the other external services (email, media, …). Callers
get Tunnel-shaped helpers; they never import the Composio SDK or craft REST
URLs themselves.

Two jobs, kept separate on purpose (enable ≠ connect):

- **Catalogue** — list toolkits, categories, and tools. Needs only the API
  key. Used when an org admin *enables* an app and defines policy.
- **Auth** — start an OAuth Connect Link and identify the org's Composio
  user. Needed only when someone *connects* an account so agents can run.

The CrewAI session that executes tools still uses the official
`composio` / `composio_crewai` SDK inside `engine.crewai_tools.composio_provider`
— that path pins `connected_accounts` and must not go through this thin REST
wrapper. Do not "unify" them into one client without re-testing execution.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

BASE = 'https://backend.composio.dev/api/v3'
TIMEOUT = 20

# Browsing is interactive — a category click and every keystroke of search is a
# round trip. A few minutes of per-process cache keeps that from becoming a few
# hundred identical calls, and a toolkit catalogue does not change by the hour.
_TTL = 300
_cache: dict[str, tuple[float, object]] = {}


class ComposioError(RuntimeError):
    """Anything Composio-shaped that failed. Callers catch this, never urllib."""


# ── Risk (catalogue → our Approval defaults) ────────────────────────

# Verbs that leave the building. Composio's tags cannot tell GMAIL_SEND_EMAIL
# from GMAIL_CREATE_EMAIL_DRAFT — both are plain writes as far as the
# annotations go — so external is read off the slug.
EXTERNAL_VERBS = (
    'SEND', 'REPLY', 'POST', 'PUBLISH', 'SHARE', 'INVITE',
    'PAY', 'CHARGE', 'REFUND', 'TRANSFER', 'TWEET',
)


def risk_for(slug, tags):
    """Read / Write / External / Irreversible from MCP tags + slug verbs."""
    tags = set(tags or ())
    if 'destructiveHint' in tags:
        return 'irreversible'
    if 'readOnlyHint' in tags:
        return 'read'
    parts = set(slug.upper().split('_'))
    if parts & set(EXTERNAL_VERBS):
        return 'external'
    return 'write'


# ── REST ────────────────────────────────────────────────────────────

def _get(path, **params):
    query = {k: v for k, v in params.items() if v not in (None, '')}
    url = f'{BASE}{path}'
    if query:
        url = f'{url}?{urllib.parse.urlencode(query)}'

    hit = _cache.get(url)
    if hit and time.monotonic() - hit[0] < _TTL:
        return hit[1]

    key = getattr(settings, 'COMPOSIO_API_KEY', '')
    if not key:
        raise ComposioError('COMPOSIO_API_KEY is not set')

    request = urllib.request.Request(url, headers={'x-api-key': key})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise ComposioError(f'Composio {exc.code} on {path}') from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ComposioError(f'Composio unreachable: {exc}') from exc

    _cache[url] = (time.monotonic(), payload)
    return payload


# Categories the catalogue rail actually surfaces. Composio's full
# /toolkits/categories list is long and noisy (duplicates, niche tags); these
# are the primary buckets. Always intersect with the live response so we never
# invent an id that returns an empty page.
PRIMARY_CATEGORY_IDS = (
    'productivity',
    'crm',
    'marketing',
    'developer-tools',
    'communication',
    'collaboration',
    'project-management',
    'ai',
    'entertainment',
    'social-media',
    'hr-legal',
    'finance',
    'ticketing',
    'scheduling',
)


def categories(*, primary_only=True, with_counts=True):
    """Toolkit categories from Composio, deduplicated.

    The endpoint repeats ids and mixes casing, so the first spelling of each
    id wins. By default the rail only shows primary buckets (with live
    totals) — the full list is too dense to scan.
    """
    payload = _get('/toolkits/categories')
    seen = {}
    for row in payload.get('items', []):
        key = (row.get('id') or '').strip()
        if key and key not in seen:
            seen[key] = (row.get('name') or key).strip()

    if primary_only:
        ordered = []
        lower = {k.lower(): k for k in seen}
        for preferred in PRIMARY_CATEGORY_IDS:
            real = lower.get(preferred.lower())
            if real:
                ordered.append({'id': real, 'name': seen[real]})
        # Prefer the primary set; if Composio renamed everything, fall back
        # to a short slice of whatever came back rather than an empty rail.
        rows = ordered or [{'id': k, 'name': v} for k, v in list(seen.items())[:12]]
    else:
        rows = [{'id': k, 'name': v} for k, v in seen.items()]

    if with_counts:
        counted = []
        for row in rows:
            try:
                row['count'] = toolkits(category=row['id'], limit=1)['total']
            except ComposioError:
                row['count'] = 0
            # Category ids that exist in Composio's list but match no toolkits
            # (stale / alias ids) — drop them so the rail never shows a 0.
            if row['count']:
                counted.append(row)
        rows = counted
    return rows

def toolkits(*, search='', category='', cursor='', limit=30):
    """One page of the catalogue. Pass `cursor` from the previous page for
    pagination — Composio's `next_cursor` / `total_items`."""
    payload = _get('/toolkits', search=search, category=category,
                   cursor=cursor, limit=limit)
    return {
        'items': [_toolkit(row) for row in payload.get('items', [])],
        'cursor': payload.get('next_cursor') or '',
        'total': payload.get('total_items') or 0,
    }


def toolkit(slug):
    for row in toolkits(search=slug, limit=10)['items']:
        if row['slug'] == slug:
            return row
    return None


def tools(toolkit_slug, *, search='', cursor='', limit=100):
    """Actions inside one toolkit. No connected account required."""
    payload = _get('/tools', toolkit_slug=toolkit_slug, search=search,
                   cursor=cursor, limit=limit)
    return {
        'items': [_tool(row) for row in payload.get('items', [])],
        'cursor': payload.get('next_cursor') or '',
        'total': payload.get('total_items') or 0,
    }


def _toolkit(row):
    meta = row.get('meta') or {}
    cats = [c.get('name', '') for c in meta.get('categories') or []]
    # Prefer category *ids* when present — those match GET /toolkits?category=
    cat_ids = [c.get('id', '') for c in meta.get('categories') or []]
    name = row.get('name', '')
    return {
        'slug': row.get('slug', ''),
        'name': name,
        'initial': (name or row.get('slug') or '?')[0].upper(),
        'logo': meta.get('logo', ''),
        'description': meta.get('description', ''),
        'tools_count': meta.get('tools_count') or 0,
        'version': meta.get('version', ''),
        'category': (cat_ids[0] or cats[0] or ''),
        'category_label': (cats[0] or cat_ids[0] or ''),
        'categories': cats,
        'no_auth': bool(row.get('no_auth')),
    }


def _tool(row):
    slug = row.get('slug', '')
    tags = row.get('tags') or []
    return {
        'slug': slug,
        'name': row.get('name', ''),
        'description': row.get('description', ''),
        'risk': risk_for(slug, tags),
        'version': row.get('version', ''),
        'scopes': row.get('scopes') or [],
    }


# ── Auth (OAuth Connect Link + revoke) ──────────────────────────────

def org_user_id(org) -> str:
    """Composio's `user_id` for shared org connections — the org, not a person."""
    return f'org-{org.subdomain}'


def person_user_id(user) -> str:
    """Composio's `user_id` for a personal connection — the person, not the org."""
    return f'user-{user.pk}'


def start_connect(org, toolkit_slug: str, callback_url: str, *, user=None,
                  mode: str = 'personal') -> str:
    """Kick off OAuth for one toolkit. Returns the Connect Link URL.

    Shared mode authorizes as the org. Personal mode authorizes as `user`
    so each person gets their own connected account.
    """
    from composio import Composio

    if mode == 'shared' or user is None:
        uid = org_user_id(org)
    else:
        uid = person_user_id(user)

    client = Composio(api_key=getattr(settings, 'COMPOSIO_API_KEY', None) or None)
    session = client.sessions.create(user_id=uid, manage_connections=False)
    connection_request = session.authorize(toolkit_slug, callback_url=callback_url)
    return connection_request.redirect_url


def search_use_cases(user_id: str, queries: list[str], *,
                     toolkits: list[str] | None = None) -> list[dict]:
    """Server-side Composio search — playbooks for English use-case phrases.

    Uses a short-lived Tool Router session (not DIRECT_TOOLS) so
    `session.search` works. Runtime agents call COMPOSIO_SEARCH_TOOLS via the
    CrewAI session in `engine.crewai_tools` instead; this helper is for
    offline / admin tooling that needs the same shape without an agent loop.

    Returns one dict per query with plan steps, pitfalls, and tool slugs.
    Failures for individual queries are skipped rather than raised.
    """
    queries = [q.strip() for q in (queries or []) if (q or '').strip()]
    if not queries:
        return []

    from composio import Composio

    key = getattr(settings, 'COMPOSIO_API_KEY', '') or None
    if not key:
        raise ComposioError('COMPOSIO_API_KEY is not set')

    kwargs = dict(user_id=user_id, manage_connections=False)
    if toolkits:
        kwargs['toolkits'] = list(toolkits)

    try:
        client = Composio(api_key=key)
        session = client.sessions.create(**kwargs)
    except Exception as exc:
        raise ComposioError(f'Composio session failed: {exc}') from exc

    out = []
    for query in queries:
        try:
            response = session.search(query=query)
        except Exception:
            continue
        results = getattr(response, 'results', None) or []
        for row in results:
            if getattr(row, 'error', None):
                continue
            out.append({
                'use_case': getattr(row, 'use_case', query) or query,
                'primary_tool_slugs': list(getattr(row, 'primary_tool_slugs', None) or []),
                'related_tool_slugs': list(getattr(row, 'related_tool_slugs', None) or []),
                'recommended_plan_steps': list(getattr(row, 'recommended_plan_steps', None) or []),
                'known_pitfalls': list(getattr(row, 'known_pitfalls', None) or []),
                'toolkits': list(getattr(row, 'toolkits', None) or []),
                'difficulty': getattr(row, 'difficulty', None) or '',
            })
    return out


def revoke(connected_account_id: str) -> None:
    """Revoke a connected account at Composio (`connected_accounts.revoke`).

    Best-effort: some toolkits refuse programmatic revoke. Callers still clear
    local state either way.
    """
    if not connected_account_id:
        return
    from composio import Composio
    from composio import exceptions as composio_exc

    client = Composio(api_key=getattr(settings, 'COMPOSIO_API_KEY', None) or None)
    try:
        client.connected_accounts.revoke(connected_account_id)
    except (
        composio_exc.ComposioConnectedAccountRevocationNotSupportedError,
        composio_exc.ComposioConnectedAccountNotRevokableError,
        Exception,
    ) as exc:
        raise ComposioError(f'Could not revoke {connected_account_id}: {exc}') from exc


# Back-compat aliases used while call sites migrate off tools.composio_api.
ComposioApiError = ComposioError
