"""The Composio v3 REST API, spoken directly.

The Python SDK is still used for the OAuth round-trip (composio_service), where
it owns the session and connected-account bookkeeping. Browsing is a different
job: 1,562 toolkits, searched and filtered from the page as the user types, and
the SDK gives no cursor-paged catalogue call. So the catalogue is read straight
off the REST API.

Nothing here touches the database. The catalogue is Composio's, not ours — the
only rows we keep are for toolkits an org has actually connected, because those
are the ones policy hangs off.
"""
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


class ComposioApiError(RuntimeError):
    pass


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
        raise ComposioApiError('COMPOSIO_API_KEY is not set')

    request = urllib.request.Request(url, headers={'x-api-key': key})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise ComposioApiError(f'Composio {exc.code} on {path}') from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ComposioApiError(f'Composio unreachable: {exc}') from exc

    _cache[url] = (time.monotonic(), payload)
    return payload


# ── Risk ────────────────────────────────────────────────────────────

# Verbs that leave the building. Composio's tags cannot tell GMAIL_SEND_EMAIL
# from GMAIL_CREATE_EMAIL_DRAFT — both are plain writes as far as the
# annotations go — but the difference is the whole point of an approval, so it
# is read off the slug. Anything matched here outranks a plain write.
# Verbs only. 'EMAIL' and 'MESSAGE' look tempting and are wrong: they are the
# noun in GMAIL_CREATE_EMAIL_DRAFT and GMAIL_ADD_LABEL_TO_EMAIL, neither of
# which sends anything.
EXTERNAL_VERBS = (
    'SEND', 'REPLY', 'POST', 'PUBLISH', 'SHARE', 'INVITE',
    'PAY', 'CHARGE', 'REFUND', 'TRANSFER', 'TWEET',
)


def risk_for(slug, tags):
    """Read / Write / External / Irreversible, from the tool's own MCP
    annotation hints where they carry a signal and its slug where they don't.

    `openWorldHint` is on roughly four tools in five, so it is noise here
    rather than a signal about reaching outside the org.
    """
    tags = set(tags or ())
    if 'destructiveHint' in tags:
        return 'irreversible'
    if 'readOnlyHint' in tags:
        return 'read'
    parts = set(slug.upper().split('_'))
    if parts & set(EXTERNAL_VERBS):
        return 'external'
    return 'write'


# ── Catalogue ───────────────────────────────────────────────────────

def categories():
    """Toolkit categories, deduplicated.

    The endpoint repeats ids and mixes casing on the name ('productivity' and
    'Productivity & Project Management' both appear, some twice), so the first
    spelling of each id wins and the rest are dropped.
    """
    payload = _get('/toolkits/categories')
    seen = {}
    for row in payload.get('items', []):
        key = row.get('id')
        if key and key not in seen:
            seen[key] = row.get('name') or key
    return [{'id': k, 'name': v.title()} for k, v in seen.items()]


def toolkits(*, search='', category='', cursor='', limit=30):
    """One page of the catalogue, already flattened out of Composio's `meta`
    envelope so a template never reaches through two dicts to print a name."""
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
    name = row.get('name', '')
    return {
        'slug': row.get('slug', ''),
        'name': name,
        # Matches Integration.initial, so one logo component renders both a
        # connected row and a catalogue card.
        'initial': (name or row.get('slug') or '?')[0].upper(),
        'logo': meta.get('logo', ''),
        'description': meta.get('description', ''),
        'tools_count': meta.get('tools_count') or 0,
        'version': meta.get('version', ''),
        'category': cats[0].title() if cats else '',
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
