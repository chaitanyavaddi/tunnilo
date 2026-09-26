from django.conf import settings

DEFAULT_PRIMARY    = '#a03e10'
DEFAULT_SOFT       = '#c58e7c'
DEFAULT_SECONDARY  = '#101D4A'
DEFAULT_BACKGROUND = '#f6f2ea'


def brand(request):
    """The org's four brand colours (primary / soft / secondary / background),
    each falling back to the project-wide default. These drive the CSS custom
    properties injected by the shell layouts, so re-tinting the whole app for a
    tenant is just these four values.

    Primary and soft are separate on purpose: primary carries the actions and
    soft carries the tinted surfaces underneath them. Deriving one from the
    other would force a mid-tone that is too weak for a button and too strong
    for the chip behind it."""
    org = getattr(request, 'org', None)

    def pick(field, setting, default):
        value = getattr(org, field, '') if org else ''
        return value or getattr(settings, setting, default)

    return {
        'brand_primary':    pick('brand_primary',    'BRAND_PRIMARY',    DEFAULT_PRIMARY),
        'brand_soft':       pick('brand_soft',       'BRAND_SOFT',       DEFAULT_SOFT),
        'brand_secondary':  pick('brand_secondary',  'BRAND_SECONDARY',  DEFAULT_SECONDARY),
        'brand_background': pick('brand_background', 'BRAND_BACKGROUND', DEFAULT_BACKGROUND),
        'brand_font_url':    getattr(settings, 'BRAND_FONT_URL',    ''),
        'brand_font_family': getattr(settings, 'BRAND_FONT_FAMILY', "'Inter', system-ui, sans-serif"),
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
