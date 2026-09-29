"""The team's Integrations screen — what the org made available, narrowed here.

Dashboard hosts the page (cross-cuts integrations + access requests + team).
Domain work lives in IntegrationService; permissions are django-rules via
CurrentTeamPermissionRequiredMixin — same discipline as teams.views.
"""
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from core import composio
from integrations.schemas import (
    ConnectSchema, RequestAccessSchema, ToolApprovalSchema, ToolToggleSchema,
)
from integrations.service import IntegrationService, TeamToolRow
from orgs.rules import is_org_admin
from teams.mixins import CurrentTeamPermissionRequiredMixin
from teams.models import TeamMember
from teams.service import TeamService
from tools.models import Approval, Integration, IntegrationTool, TeamIntegrationTool
from utils.view_helper import htmx, redirect_to

PARTIALS = 'partials/team/'


def _integrations_url(**query):
    base = reverse('team_integrations')
    if not query:
        return base
    qs = '&'.join(f'{k}={v}' for k, v in query.items() if v is not None and v != '')
    return f'{base}?{qs}' if qs else base


def _normalize_tab(raw):
    if raw in ('', None, 'connected'):
        return 'enabled'
    return raw


class TeamIntegrationsView(CurrentTeamPermissionRequiredMixin, View):
    permission_required = 'teams.view_team'

    def get(self, request):
        team = self.team
        can_manage = request.user.has_perm('teams.manage_integrations', team)
        tab = _normalize_tab(request.GET.get('tab'))

        board = IntegrationService.board_for_team(team, request.user)
        # Tools-on first so the Enabled list reads available → empty.
        board = sorted(board, key=lambda r: (0 if r.enabled_tools else 1, r.integration.name.lower()))

        available_slugs = {row.integration.toolkit_slug for row in board}
        org_enabled = {
            row.toolkit_slug: row
            for row in Integration.objects.filter(org=request.org)
        }

        selected = IntegrationService.get_for_team(team, request.GET.get('app', ''))
        if selected is None and tab == 'enabled' and board:
            selected = board[0].integration

        try:
            categories = IntegrationService.categories()
        except composio.ComposioError:
            categories = []

        context = {
            'active': 'integrations',
            'title': 'Integrations',
            'team': team,
            'can_manage': can_manage,
            'is_org_admin': is_org_admin(request.user, request.org),
            'team_admins': list(
                TeamService.get_team_members(team).filter(role=TeamMember.Role.ADMIN)
            ),
            'tab': tab,
            'tab_options': [
                {'value': 'enabled', 'label': 'Enabled'},
                {'value': 'browse', 'label': 'Browse 1,500+ apps'},
            ],
            'show_options': [
                {'value': 'enabled', 'label': 'Enabled'},
                {'value': 'all', 'label': 'All'},
            ],
            'rows': board,
            'enabled_count': len(board),
            'selected': selected,
            'approval_choices': Approval.choices,
            'categories': categories,
            'available_slugs': available_slugs,
            'org_enabled_slugs': set(org_enabled),
            'org_connected': org_enabled,
            'integrations_url': reverse('team_integrations'),
        }
        context.update(self._pane(request, team, selected, can_manage))

        if tab == 'browse':
            context.update(self._browse(request, team, available_slugs, org_enabled))

        target = request.GET.get('partial', '')
        if htmx(request) and target:
            return render(request, f'{PARTIALS}{target}.html', context)
        return render(request, 'pages/team/integrations.html', context)

    def _browse(self, request, team, available_slugs, org_enabled):
        category = request.GET.get('category', '')
        try:
            page = IntegrationService.catalogue(
                search=request.GET.get('q', ''),
                category=category,
                cursor=request.GET.get('cursor', ''),
                limit=int(request.GET.get('limit') or 30),
                enabled_slugs=set(org_enabled),
            )
            # "All apps" must stay the unfiltered total — page['total'] shrinks
            # when a category is selected.
            if category or request.GET.get('q'):
                all_total = IntegrationService.catalogue(limit=1)['total']
            else:
                all_total = page['total']
        except composio.ComposioError as exc:
            return {
                'catalogue': [], 'catalogue_error': str(exc),
                'catalogue_total': 0, 'catalogue_all_total': 0, 'catalogue_cursor': '',
            }

        pending = IntegrationService.pending_toolkit_slugs(request.org, team)
        for row in page['items']:
            slug = row['slug']
            row['available_to_team'] = slug in available_slugs
            row['org_enabled'] = slug in org_enabled
            row['pending_request'] = slug in pending
        # Available to this team first; everything else after.
        page['items'].sort(key=lambda row: (0 if row['available_to_team'] else 1, row['name'].lower()))
        return {
            'catalogue': page['items'],
            'catalogue_total': page['total'],
            'catalogue_all_total': all_total,
            'catalogue_cursor': page['cursor'],
            'catalogue_error': '',
        }

    def _pane(self, request, team, selected, can_manage):
        if selected is None:
            return {
                'pane_tools': [], 'pane_tab': 'tools', 'enabled_count': 0,
                'user_connected': False, 'shared_connected': False,
            }
        show = request.GET.get('show', 'all')
        rows = IntegrationService.team_tool_rows(
            selected, team, show=show, query=request.GET.get('tq', ''))
        return {
            'pane_tools': rows,
            'pane_tab': request.GET.get('pane', 'tools'),
            'pane_show': show,
            'pane_query': request.GET.get('tq', ''),
            'enabled_count': IntegrationService.team_enabled_count(selected, team),
            'can_manage': can_manage,
            'user_connected': IntegrationService.is_connected_for(
                selected, request.user, lane=IntegrationTool.Lane.PERSONAL),
            'shared_connected': IntegrationService.is_connected_for(
                selected, request.user, lane=IntegrationTool.Lane.SHARED),
        }


class TeamToolToggleView(CurrentTeamPermissionRequiredMixin, View):
    permission_required = 'teams.manage_integrations'

    def post(self, request, tool_id):
        data = ToolToggleSchema.from_post(request)
        tool = get_object_or_404(
            IntegrationTool, pk=tool_id, integration__org=request.org, is_enabled=True,
        )
        if not IntegrationService.is_available_to(tool.integration, self.team):
            raise PermissionDenied(
                f'{tool.integration.name} is not available to {self.team.name}.')
        IntegrationService.set_team_tool(self.team, tool, enabled=data.enabled)
        return self._row(request, tool)

    def _row(self, request, tool):
        policy = TeamIntegrationTool.objects.filter(team=self.team, tool=tool).first()
        team_on = True if policy is None else policy.is_enabled
        team_approval = (
            policy.approval if policy and policy.approval is not None
            else tool.approval)
        return render(request, f'{PARTIALS}policy_row.html', {
            'row': TeamToolRow(
                tool=tool,
                team_enabled=team_on,
                team_approval=team_approval,
                grant=IntegrationService.resolve(tool, team=self.team),
            ),
            'selected': tool.integration,
            'team': self.team,
            'can_manage': True,
            'approval_choices': Approval.choices,
            'enabled_count': IntegrationService.team_enabled_count(
                tool.integration, self.team),
        })


class TeamToolApprovalView(TeamToolToggleView):
    permission_required = 'teams.manage_integrations'

    def post(self, request, tool_id):
        data = ToolApprovalSchema.from_post(request)
        if not data.is_valid():
            return redirect_to(request, _integrations_url())
        tool = get_object_or_404(
            IntegrationTool, pk=tool_id, integration__org=request.org, is_enabled=True,
        )
        if not IntegrationService.is_available_to(tool.integration, self.team):
            raise PermissionDenied(
                f'{tool.integration.name} is not available to {self.team.name}.')
        IntegrationService.set_team_tool(self.team, tool, approval=data.approval)
        return self._row(request, tool)


class TeamRequestAccessView(CurrentTeamPermissionRequiredMixin, View):
    permission_required = 'teams.manage_integrations'

    def post(self, request):
        data = RequestAccessSchema.from_post(request)
        if not data.is_valid():
            return redirect_to(request, _integrations_url(tab='browse'))

        integration = Integration.objects.filter(
            org=request.org, toolkit_slug=data.toolkit,
        ).first()

        if IntegrationService.pending_request(
                request.org, team=self.team, integration=integration,
                toolkit_slug=data.toolkit):
            return redirect_to(
                request, _integrations_url(tab='browse', q=data.toolkit))

        if integration and IntegrationService.is_available_to(integration, self.team):
            return redirect_to(
                request, _integrations_url(tab='enabled', app=data.toolkit))

        IntegrationService.request_access(
            request.org, request.user,
            team=self.team,
            integration=integration,
            toolkit_slug=data.toolkit or (
                integration.toolkit_slug if integration else ''),
            note=data.note or (
                f'{self.team.name} would like access to {data.toolkit or "this app"}.'),
        )
        return redirect_to(request, _integrations_url(tab='browse', q=data.toolkit))


class TeamConnectView(CurrentTeamPermissionRequiredMixin, View):
    """Any team member connects their own personal account."""
    permission_required = 'teams.view_team'

    def post(self, request):
        data = ConnectSchema.from_post(request)
        if not data.is_valid():
            return redirect_to(request, _integrations_url())

        integration = IntegrationService.get_for_team(self.team, data.toolkit)
        if integration is None:
            raise PermissionDenied('This app is not available to your team.')

        next_url = (request.POST.get('next') or '').strip()
        # Only same-origin relative paths — OAuth callback must not become an
        # open redirect.
        if next_url and not next_url.startswith('/'):
            next_url = ''

        callback = request.build_absolute_uri(
            f'{reverse("org_integration_callback")}?toolkit={data.toolkit}'
            f'&lane={IntegrationTool.Lane.PERSONAL}')
        if next_url:
            from urllib.parse import quote
            callback += f'&next={quote(next_url, safe="")}'
        try:
            url = IntegrationService.start_connect(
                request.org, data.toolkit, callback,
                user=request.user, lane=IntegrationTool.Lane.PERSONAL,
            )
        except composio.ComposioError:
            return redirect_to(
                request, next_url or _integrations_url(tab='enabled', app=data.toolkit))
        return redirect_to(request, url)


class TeamDisconnectView(CurrentTeamPermissionRequiredMixin, View):
    """Drop this person's personal connection. Shared is org-only."""
    permission_required = 'teams.view_team'

    def post(self, request):
        data = ConnectSchema.from_post(request)
        if not data.is_valid():
            return redirect_to(request, _integrations_url())

        integration = IntegrationService.get_for_team(self.team, data.toolkit)
        if integration is None:
            raise PermissionDenied('This app is not available to your team.')

        IntegrationService.disconnect(
            integration, user=request.user, lane=IntegrationTool.Lane.PERSONAL)
        return redirect_to(
            request, _integrations_url(tab='enabled', app=data.toolkit))
