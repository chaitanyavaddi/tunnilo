"""Template helpers the new UI actually uses.

Deliberately short. Anything that formats markup belongs in a cotton
component, not here — FRONTEND.md rule 4. What survives is the two things a
component genuinely cannot do: render agent markdown, and read the query
string that view state lives in.
"""
from django import template
from django.utils.safestring import mark_safe

from core.icons import ICONS

register = template.Library()


@register.simple_tag
def icon_paths(name):
    """The inner markup of one icon (see core.icons).

    A tag rather than a dict lookup in the template because the paths are
    trusted markup that has to go out unescaped, and because an unknown name
    should render an empty icon rather than the string "None" — a missing
    glyph is a visual bug, a stray word in the middle of a button is a broken
    page.
    """
    return mark_safe(ICONS.get(name, ''))


@register.filter
def initials(name):
    """A person's initials, for <c-primitives.avatar>.

    One place decides, so the same person is never "DV" in the rail and "D"
    in a task row. Falls back through the email local part, because a user
    who never set a name still has to be recognisable.
    """
    if not name:
        return ''
    cleaned = str(name).strip()
    if '@' in cleaned and ' ' not in cleaned:
        cleaned = cleaned.split('@', 1)[0].replace('.', ' ').replace('_', ' ')
    parts = [p for p in cleaned.split() if p]
    if not parts:
        return ''
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()


@register.filter
def tool_step_label(name):
    """A tool slug as a short step title — slack_find_users → Find users."""
    if not name:
        return ''
    text = str(name).replace('-', '_').strip()
    parts = [p for p in text.split('_') if p]
    if not parts:
        return str(name)
    # Drop a leading toolkit token when the rest still reads as a verb phrase.
    known = {
        'slack', 'gmail', 'notion', 'github', 'google', 'composio',
        'semrush', 'slackbot',
    }
    if len(parts) > 1 and parts[0].isalpha() and parts[0].lower() in known:
        parts = parts[1:]
    return ' '.join(p[:1].upper() + p[1:].lower() for p in parts)


@register.filter
def markdown(text):
    """Agent replies arrive as markdown. Raw HTML in the source is escaped —
    see core.markdown for why that isn't configurable."""
    from core.markdown import render_markdown
    return render_markdown(text)


@register.filter
def eq(a, b):
    return a == b


@register.filter
def dashed(value):
    """`in_queue` as `in-queue`.

    Status values are snake_case on the model (they are database values) and
    kebab-case as design tokens. Converting here keeps one spelling in the
    component maps instead of listing both.
    """
    return str(value or '').replace('_', '-')


@register.filter
def in_set(value, collection):
    """`{% if node.key|in_set:open_keys %}` — plain `in` doesn't work in a
    Django template when the right-hand side is a variable."""
    return value in (collection or ())


@register.filter
def is_current(slug, active_slug):
    """Whether this sidebar row is the one being looked at.

    Deliberately not a bare `==`. Only an agent carries a slug — a folder has
    none — so with nothing selected both sides are empty, and equality alone
    drew every folder as the selected row.
    """
    return bool(slug) and slug == active_slug


@register.filter
def operation_refs_json(resources):
    """The `{{ }}` picker's whole data source, as JSON on the element.

    Rendered rather than fetched: this is the same list the pane beside the
    editor already draws, and a second round-trip for it would be a second
    place for the two to disagree about what an operation may reach.
    """
    import json

    if not resources:
        return '[]'
    rows = [
        {'kind': 'tool', 'slug': tool.slug, 'name': tool.name,
         'detail': tool.get_kind_display(), 'on': on}
        for tool, on in resources.get('tools', [])
    ] + [
        {'kind': 'knowledge', 'slug': source.slug, 'name': source.name,
         'detail': source.get_source_type_display(), 'on': on}
        for source, on in resources.get('knowledge', [])
    ]
    return json.dumps(rows)


# ── URL-as-state helpers ─────────────────────────────────────────────
# View state (which sidebar folders are open, which tab is showing, the
# search term) lives in the query string rather than in JS or the session, so
# any screen — a specific agent with its folder expanded on a given tab — is
# reachable and shareable as a plain URL, and survives a full page reload.
#
# This is also why hx-live is enough for the rest (PORT_PLAN.md 2.1): the
# state worth keeping is already in the URL, so what is left for the client
# is genuinely local and momentary.


def _qs(params):
    encoded = params.urlencode()
    return f"?{encoded}" if encoded else ""


@register.simple_tag(takes_context=True)
def qs_set(context, **kwargs):
    """Current query string with `kwargs` replaced. A value of None or ''
    drops the key. Called with no arguments it just re-emits the current
    query string — used to carry view state across a path change."""
    request = context["request"]
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return _qs(params)


@register.simple_tag(takes_context=True)
def qs_replace(context, key, value, **extra):
    """Like qs_set, but the key is an argument rather than a kwarg name.

    Templates cannot splat a variable into `{% qs_set tab=… %}` — the key
    has to be a literal. Segmented controls pass the param name in, so they
    need this form. Extra kwargs are forwarded to `qs_set` (Tasks clears
    `menu` when the period changes so a filter dropdown does not stay open).
    """
    return qs_set(context, **{str(key): value, **extra})


@register.simple_tag(takes_context=True)
def qs_toggle(context, key, value, **extra):
    """Current query string with `value` toggled inside the comma-separated
    list held at `key` — what an expand/collapse link posts back.

    `value` is coerced to `str` up front: the query string is always text, so
    a caller handing over a pk (an `int`, from `member.user.pk`) must compare
    and join against the same type or `",".join` breaks on the first mixed
    list and membership never matches at all.

    Extra kwargs are applied with the same rules as `qs_set` — Tasks uses
    `menu='agent'` so a multi-select filter dropdown can stay open across the
    htmx swap that redraws the board.
    """
    request = context["request"]
    params = request.GET.copy()
    value = str(value)
    current = [v for v in params.get(key, "").split(",") if v]
    if value in current:
        current.remove(value)
    else:
        current.append(value)
    if current:
        params[key] = ",".join(current)
    else:
        params.pop(key, None)
    for extra_key, extra_value in extra.items():
        if extra_value in (None, ""):
            params.pop(extra_key, None)
        else:
            params[extra_key] = extra_value
    return _qs(params)
