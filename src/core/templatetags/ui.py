from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

from core.avatars import agent_avatar_params as _build_agent_avatar_params
from core.avatars import agent_avatar_url as _build_agent_avatar_url
from core.svg_icons import ICONS

register = template.Library()


@register.simple_tag
def agent_avatar_url(seed):
    """Full DiceBear URL (svg) for a given seed (e.g. an agent's name)."""
    return _build_agent_avatar_url(seed)


@register.simple_tag
def agent_avatar_params():
    """Just the style + colour query string, no seed — for client-side (Alpine)
    URLs that need to interpolate a live-typed seed themselves."""
    return _build_agent_avatar_params()


NAV_LINK_BASE = (
    "flex items-center gap-1.5 rounded-lg px-1.5 py-0.5 text-sm font-normal "
    "no-underline whitespace-nowrap overflow-hidden border transition-colors "
    "[&_svg]:shrink-0 "
    # idle
    "border-dashed border-transparent text-ink "
    # hover — suppressed once active, so the solid border isn't overridden
    "[&:not(.is-active):hover]:border-border-strong "
    # active — the server re-renders the whole nav as an htmx out-of-band swap
    # on navigation (see dashboard.views._dash_partial), so no JS toggling
    "[&.is-active]:border-solid [&.is-active]:border-border "
    "[&.is-active]:bg-bg-sec"
)


def _nav_item_class(is_active):
    """Nav row styling, three states:
      idle   — transparent border; only the icon tile reads against the sidebar
      hover  — dashed border appears (border stays 1px throughout, so nothing shifts)
      active — solid border + row background

    Both states live in one class string keyed off `.is-active`, so the server
    renders the initial state and JS only toggles a single class after an htmx
    swap — same pattern as `.is-open` on the settings accordion.

    The active row background is the same token as the icon tile
    (--brand-background), so the tile blends into a selected row while reading
    as a distinct chip on an unselected one.
    """
    return f"{NAV_LINK_BASE} is-active" if is_active else NAV_LINK_BASE


@register.filter
def markdown(text):
    """Agent replies arrive as markdown. Raw HTML in the source is escaped —
    see core.markdown for why that isn't configurable."""
    from core.markdown import render_markdown
    return render_markdown(text)


@register.filter
def email_initial(email):
    return email[0].upper() if email else "U"


@register.filter
def email_local(email):
    return email.split("@")[0] if email else "there"


@register.filter
def is_current(slug, active_slug):
    """Whether this sidebar row is the one being looked at.

    Deliberately not a bare `==`. Only an item carries a slug — a folder and a
    person have none — so with nothing selected both sides are empty, and
    equality alone drew every folder in the rail as the selected row.
    """
    return bool(slug) and slug == active_slug


@register.filter
def eq(a, b):
    return a == b


SKILL_FILTER_LABELS = {"all": "All skills", "mine": "My skills", "team": "Team skills"}


@register.simple_tag
def skill_filter_label(skill_filter):
    return SKILL_FILTER_LABELS.get(skill_filter, "All skills")


AGENT_TEAM_LABELS = {
    "all": "All teams",
    "platform-qa": "Platform QA",
    "studio-automation": "Studio Automation",
    "ai-apps-automation": "AI Apps Automation",
}


@register.simple_tag
def agent_team_label(agent_team):
    return AGENT_TEAM_LABELS.get(agent_team, "All teams")


@register.simple_tag
def nav_link_class(active, key):
    return _nav_item_class(active == key)


@register.simple_tag
def nav_item_class(is_active):
    return _nav_item_class(bool(is_active))


@register.simple_tag
def svg_icon(name, size=16, extra_class=""):
    """Render a Lucide outline icon. Stroke-based (not filled) — the wrapping
    <svg> supplies the stroke attrs so the path data in ICONS stays bare."""
    paths = ICONS.get(name, "")
    return mark_safe(
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" '
        f'class="{escape(extra_class)}">{paths}</svg>'
    )


@register.simple_tag
def svg_icon_duo(name, size=16, extra_class=""):
    """Two-layer 'duotone' take on the same glyph: a low-opacity filled
    backdrop circle behind the crisp full-opacity stroke on top. Both driven
    by currentColor, so hover/accent/dark-mode theming still works — unlike
    a third-party duo set with two hardcoded hex values baked in. Same
    Lucide-derived path data as svg_icon, just rendered in an extra layer —
    no new artwork, no new license."""
    paths = ICONS.get(name, "")
    return mark_safe(
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" '
        f'class="{escape(extra_class)}">'
        f'<circle cx="12" cy="12" r="11" fill="currentColor" opacity="0.14" />'
        f'<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{paths}</g>'
        f'</svg>'
    )


# ── URL-as-state helpers ─────────────────────────────────────────────
# View state (which tree branches are open, which tab is showing, the
# search term) lives in the query string rather than in JS or the session,
# so any screen — a specific agent with its branch expanded on a given tab —
# is reachable and shareable as a plain URL, and survives a full page reload.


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
def qs_toggle(context, key, value):
    """Current query string with `value` toggled inside the comma-separated
    list held at `key` — this is what expand/collapse links post back."""
    request = context["request"]
    params = request.GET.copy()
    current = [v for v in params.get(key, "").split(",") if v]
    if value in current:
        current.remove(value)
    else:
        current.append(value)
    if current:
        params[key] = ",".join(current)
    else:
        params.pop(key, None)
    return _qs(params)


@register.filter
def in_set(value, collection):
    """`{% if node.key|in_set:open_keys %}` — plain `in` doesn't work in a
    Django template when the right-hand side is a variable."""
    return value in (collection or ())


@register.filter
def operation_refs_json(resources):
    """The `{{ }}` picker's whole data source, as JSON on the element.

    Rendered rather than fetched: this is the same list the panel beside the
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
