from django.shortcuts import render
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from settings_ui.access import (
    TEAM_SECTIONS,
    can_manage_team_settings,
    normalize_section,
    resolve_team,
)
from settings_ui.panes import render_body
from settings_ui.templatetags.settings_tags import modal_context


class SettingsModalView(OrgMemberRequiredMixin, View):
    """GET the Settings dialog shell (also available as an inclusion tag)."""

    def get(self, request):
        return render(request, 'partials/settings/_modal.html', modal_context(request))


class SettingsPaneView(OrgMemberRequiredMixin, View):
    """GET nav+pane for HTMX section swaps into `#settings-body`."""

    def get(self, request):
        team = resolve_team(request)
        can_manage = can_manage_team_settings(request.user, request.org, team)
        section = normalize_section(
            request.GET.get('section', ''),
            can_manage_team=can_manage,
        )
        if section in TEAM_SECTIONS and not can_manage:
            section = 'profile'
        return render_body(request, section)
