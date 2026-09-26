import re

from django.conf import settings
from django.utils.safestring import mark_safe

# What may appear inside the <style> block base.html emits.
#
# These values go into a CSS declaration, not into HTML, and Django's HTML
# autoescaping is actively wrong there: it turned the quotes in
# `'Segoe UI'` into &#x27;, which made the whole font-family declaration
# invalid and silently dropped the entire app to the browser's default serif.
#
# So the values are marked safe — which means this allowlist is the thing
# standing between an org's settings row and a `</style><script>`. Hex,
# rgb()/hsl(), font names, spaces, commas, quotes, dots and dashes get
# through; angle brackets, semicolons, braces, backslashes and parens'
# contents do not.
_CSS_VALUE = re.compile(r"^[A-Za-z0-9 ,.'\"#%()/_-]{0,200}$")


def _css_safe(value):
    """A declaration value, or '' if it could break out of one."""
    value = (value or '').strip()
    if not value or not _CSS_VALUE.match(value):
        return ''
    return mark_safe(value)


def brand(request):
    """The seven themeable colour tokens, per request.

    base.html emits these as --brand-* custom properties; static/css/app.css
    reads each one through `var(--brand-x, <token>)`, so an org that has set
    nothing renders the palette and an org that has set something renders
    that. No other token is exposed: ivory, amber and the neutrals are
    semantic, not brand (see docs/design/DECISIONS.md section 9), and a tenant
    that could recolour ivory would break the one thing ivory means.

    Org settings does not exist yet, so today every value comes from settings.
    When it does, this is the only place that has to learn about the column —
    the CSS is already wired.
    """
    org = getattr(request, 'org', None)

    values = {}
    for name, setting in settings.BRAND_TOKENS:
        # An org override will live on the Organization row; until that column
        # exists, getattr simply misses and the setting wins.
        column = 'brand_' + name.replace('-', '_')
        override = getattr(org, column, '') if org is not None else ''
        values[name] = _css_safe(override or getattr(settings, setting, ''))

    return {
        'brand_tokens': values,
        'brand_font_url': getattr(settings, 'BRAND_FONT_URL', ''),
        'brand_font_family': _css_safe(getattr(settings, 'BRAND_FONT_FAMILY', '')),
    }


def current_team(request):
    """Two distinct, unrelated "team" concepts share this processor:
    - agent_team: the OLD session-string filter chip ('all'/'platform-qa'/...)
      for the still-mock agents/skills pages — untouched.
    - current_team_obj / user_teams: the REAL teams.Team the sidebar
      switcher now targets, persisted on OrgMember.current_team (DB, not
      session) so it survives refresh/logout/login — available on every
      page regardless of which view rendered it, mixin-based or not."""
    session = getattr(request, 'session', None)
    result = {'agent_team': session.get('agent_team', 'all') if session is not None else 'all'}

    org  = getattr(request, 'org', None)
    user = getattr(request, 'user', None)
    if org and user and getattr(user, 'is_authenticated', False):
        from teams.service import TeamService
        result['user_teams']       = TeamService.teams_for_user(org, user)
        result['current_team_obj'] = TeamService.get_current_team(org, user)
    else:
        result['user_teams']       = []
        result['current_team_obj'] = None
    return result


def sidebar(request):
    """What the sidebar shows on every page.

    This person's agent folders, the counts the menu carries, and the
    sidebar's own view state — which shelves are open (?open=), which one is
    being renamed (?rename=), which agent is selected.

    A context processor rather than per-view context because the sidebar is on
    every page: state that only arrived on the pages that thought to supply it
    meant every other page rendered a folder it could not ask about.

    Cheap by construction — the tree is two indexed queries over rows scoped
    to one owner, and it is the same list the agents page itself reads.
    """
    org  = getattr(request, 'org', None)
    user = getattr(request, 'user', None)
    state = {
        'open_keys': {v for v in request.GET.get('open', '').split(',') if v},
        'rename_key': request.GET.get('rename', ''),
        'active_agent_slug': '',
    }
    if not (org and user and getattr(user, 'is_authenticated', False)):
        return {**state, 'sidebar_folders': [], 'sidebar_loose': [],
                'sidebar_group_count': 0}

    from agents.groups import AgentGroupService
    from agents.service import AgentService
    from teams.service import TeamService

    team = TeamService.get_current_team(org, user)
    shelves, loose = AgentService.shelves(org, user, team)
    return {
        **state,
        'sidebar_folders': shelves,
        'sidebar_loose': loose,
        'sidebar_group_count': AgentGroupService.visible_to(user, org, team).count(),
    }
