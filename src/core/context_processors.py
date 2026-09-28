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
        if result['current_team_obj'] is not None:
            from tasks.models import TunnelTask
            result['current_team_obj'].open_task_count = TunnelTask.objects.filter(
                org=org, team=result['current_team_obj'],
                status__in=[TunnelTask.Status.IN_QUEUE, TunnelTask.Status.IN_PROGRESS],
            ).count()
        result['user_orgs'] = _org_memberships(user)
        # The workspace picker lives on the bare domain, not on an org's
        # subdomain, so it cannot be reversed from inside this urlconf.
        scheme = 'http' if settings.DEBUG else 'https'
        result['console_url'] = f'{scheme}://{settings.MAIN_DOMAIN}/console/'
    else:
        result['user_teams']       = []
        result['current_team_obj'] = None
        result['user_orgs']        = []
    return result


def _org_memberships(user):
    """Every organization this person belongs to, for the rail's switcher.

    Annotated rather than computed in the template: the menu shows "Owner · 3
    teams" per row, and a template counting teams per org would be one query
    per row on a menu that renders on every page.
    """
    from django.db.models import Count
    from orgs.models import OrgMember

    rows = list(
        OrgMember.objects
        .filter(user=user, org__is_active=True)
        .select_related('org')
        .order_by('org__name')
    )
    counts = dict(
        OrgMember.objects.filter(user=user)
        .values_list('org_id')
        .annotate(n=Count('org__teams', distinct=True))
    )
    for row in rows:
        row.team_count = counts.get(row.org_id, 0)
        row.is_admin = row.role in (OrgMember.Role.OWNER, OrgMember.Role.EDITOR)
    return rows


def sidebar(request):
    """What the sidebar shows on every page.

    This person's agent folders and the sidebar's own view state — which
    shelves are open (?open=), which one is being renamed (?rename=), which
    agent is selected.

    There is no GROUPS section and no group count. DECISIONS section 4
    removed the concept, not just its page.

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
        return {**state, 'sidebar_folders': [], 'sidebar_loose': [], 'sidebar_team': None}

    from agents.service import AgentService
    from teams.service import TeamService

    team = TeamService.get_current_team(org, user)
    shelves, loose = AgentService.shelves(org, user, team)
    return {
        **state,
        'sidebar_team': team,
        'sidebar_folders': shelves,
        'sidebar_loose': loose,
    }
