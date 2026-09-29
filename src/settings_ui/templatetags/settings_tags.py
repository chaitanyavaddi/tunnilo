from django import template

from settings_ui.access import (
    can_manage_team_settings,
    default_section,
    normalize_section,
    resolve_team,
)
from settings_ui.panes import pane_context

register = template.Library()

TEAM_NAV = [
    ('general', 'sliders', 'General'),
    ('members', 'users', 'Members'),
    ('approvals', 'shield', 'Approvals'),
    ('slack', 'hash', 'Slack defaults'),
]
ACCOUNT_NAV = [
    ('profile', 'user', 'Profile'),
    ('notifications', 'bell', 'Notifications'),
    ('connected', 'plug', 'Connected accounts'),
    ('preferences', 'sliders', 'Preferences'),
]


def modal_context(request, section: str | None = None) -> dict:
    team = resolve_team(request)
    can_manage = can_manage_team_settings(request.user, request.org, team)
    if section is None:
        raw = request.GET.get('section', '')
        section = normalize_section(raw, can_manage_team=can_manage)
        if not raw:
            section = default_section(request.user, request.org, team)
    else:
        section = normalize_section(section, can_manage_team=can_manage)
    ctx = pane_context(request, section)
    ctx['team_nav_items'] = TEAM_NAV
    ctx['account_nav_items'] = ACCOUNT_NAV
    return ctx


@register.inclusion_tag('partials/settings/_modal.html', takes_context=True)
def settings_modal(context):
    request = context['request']
    ctx = modal_context(request)
    # Inclusion tags don't re-run context processors — forms need csrf + request.
    ctx['request'] = request
    ctx['csrf_token'] = context.get('csrf_token')
    if ctx['csrf_token'] is None:
        from django.middleware.csrf import get_token
        ctx['csrf_token'] = get_token(request)
    ctx['user'] = getattr(request, 'user', None)
    return ctx
