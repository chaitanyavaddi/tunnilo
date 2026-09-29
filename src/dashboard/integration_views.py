"""The Integrations console: browse apps, enable one, connect an account,
decide what its tools may do and who may do it.

Enable ≠ connect. Browsing/enabling goes through `core.composio` (catalogue).
OAuth connect still uses the Composio SDK path so CrewAI execution keeps its
`connected_accounts` pin.

Personal and shared are parallel connection options. The org admin picks one
or both per app (`personal_enabled` / `shared_enabled`); each has its own
tool policy.
"""
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, render
from django.views import View

from core import composio
from dashboard.org_views import OrgConsoleView
from integrations.schemas import ConnectionOptionSchema, LaneSelectAllSchema
from integrations.service import IntegrationService
from teams.models import Team
from tools.models import Approval, Integration, IntegrationActionPolicy, IntegrationTool
from utils.view_helper import htmx, redirect_to

PARTIALS = 'partials/org/'
User = get_user_model()


def _policy_pane_context(request, integration, *, lane='personal'):
    policies = IntegrationService.action_policies(integration)
    taken = {p.action_slug for p in policies}
    catalogue = [
        t for t in integration.tools.filter(lane=lane, is_enabled=True).order_by('name')
        if t.slug not in taken
    ]
    return {
        'selected': integration,
        'pane_policies': policies,
        'pane_catalogue': catalogue,
        'pane_lane': lane,
        'approval_choices': Approval.choices,
        'enabled_count': integration.tools.filter(lane=lane, is_enabled=True).count(),
    }


def _selected(org, slug):
    if not slug:
        return None
    return (Integration.objects.filter(org=org, toolkit_slug=slug)
            .prefetch_related('tools', 'teams', 'personal_connections',
                              'action_policies').first())


def _normalize_tab(raw):
    # Old links used tab=connected; the product name is Enabled.
    if raw in ('', None, 'connected'):
        return 'enabled'
    return raw


def _lane(raw):
    if raw == IntegrationTool.Lane.SHARED:
        return IntegrationTool.Lane.SHARED
    return IntegrationTool.Lane.PERSONAL


class IntegrationsView(OrgConsoleView):
    """Both tabs and the detail pane, from one URL.

    `?tab=browse|enabled`, `?app=<slug>` for the pane, `?lane=personal|shared`
    for dual-lane tools/connection, `?q=` and `?category=` for the catalogue.
    """
    active, title = 'integrations', 'Integrations'

    def get(self, request):
        org = request.org
        tab = _normalize_tab(request.GET.get('tab'))
        enabled = list(IntegrationService.for_org(org))
        enabled_slugs = {row.toolkit_slug for row in enabled}

        selected = _selected(org, request.GET.get('app', ''))
        if selected is None and tab == 'enabled' and enabled:
            selected = _selected(org, enabled[0].toolkit_slug)

        try:
            categories = IntegrationService.categories()
        except composio.ComposioError:
            categories = []

        context = self.context(
            request,
            tab=tab,
            tab_options=[
                {'value': 'enabled', 'label': 'Enabled'},
                {'value': 'browse', 'label': 'Browse 1,500+ apps'},
            ],
            show_options=[
                {'value': 'enabled', 'label': 'Enabled'},
                {'value': 'all', 'label': 'All'},
            ],
            integrations=enabled,
            enabled_count=len(enabled),
            connected_count=len(enabled),  # legacy template key
            selected=selected,
            teams=list(Team.objects.filter(org=org).order_by('name')),
            approval_choices=Approval.choices,
            categories=categories,
            integrations_url='/org/integrations/',
        )
        context.update(self._pane(request, selected))

        if tab == 'browse':
            context.update(self._browse(request, enabled_slugs))
        else:
            context.update(self._enabled_filters(enabled, request))

        target = request.GET.get('partial', '')
        if htmx(request) and target:
            return render(request, f'{PARTIALS}{target}.html', context)
        return render(request, 'pages/org/integrations.html', context)

    def _browse(self, request, enabled_slugs):
        category = request.GET.get('category', '')
        try:
            page = IntegrationService.catalogue(
                search=request.GET.get('q', ''),
                category=category,
                cursor=request.GET.get('cursor', ''),
                limit=int(request.GET.get('limit') or 30),
                enabled_slugs=enabled_slugs,
            )
            if category or request.GET.get('q'):
                all_total = IntegrationService.catalogue(limit=1)['total']
            else:
                all_total = page['total']
        except composio.ComposioError as exc:
            return {
                'catalogue': [], 'catalogue_error': str(exc),
                'catalogue_total': 0, 'catalogue_all_total': 0, 'catalogue_cursor': '',
            }
        return {
            'catalogue': page['items'],
            'catalogue_total': page['total'],
            'catalogue_all_total': all_total,
            'catalogue_cursor': page['cursor'],
            'catalogue_error': '',
        }

    def _enabled_filters(self, enabled, request):
        counts = {}
        for row in enabled:
            counts[row.category] = counts.get(row.category, 0) + 1
        chips = [{'key': k, 'label': k or 'Uncategorised', 'count': v}
                 for k, v in sorted(counts.items()) if k]
        active = request.GET.get('category', '')
        if active:
            enabled = [row for row in enabled if row.category == active]
        return {'chips': chips, 'active_chip': active, 'integrations': enabled}

    def _pane(self, request, selected):
        if selected is None:
            return {
                'pane_tools': [], 'pane_lane': 'personal',
                'pane_policies': [], 'pane_catalogue': [],
                'user_connected': False, 'shared_connected': False,
            }
        lane = _lane(request.GET.get('lane'))
        option_on = (
            (lane == IntegrationTool.Lane.SHARED and selected.shared_enabled)
            or (lane == IntegrationTool.Lane.PERSONAL and selected.personal_enabled)
        )
        if not option_on:
            policies, catalogue, enabled_count = [], [], 0
        else:
            policies = IntegrationService.action_policies(selected)
            taken = {p.action_slug for p in policies}
            catalogue = [
                t for t in selected.tools.filter(lane=lane, is_enabled=True).order_by('name')
                if t.slug not in taken
            ]
            query = request.GET.get('tq', '').strip().lower()
            if query:
                policies = [
                    p for p in policies
                    if query in (p.action_name or '').lower()
                    or query in p.action_slug.lower()
                ]
                catalogue = [
                    t for t in catalogue
                    if query in t.name.lower() or query in t.slug.lower()
                ]
            enabled_count = selected.tools.filter(lane=lane, is_enabled=True).count()

        return {
            'pane_tools': [],
            'pane_policies': policies if option_on else [],
            'pane_catalogue': catalogue if option_on else [],
            'pane_lane': lane,
            'pane_show': request.GET.get('show', 'all'),
            'pane_query': request.GET.get('tq', ''),
            'enabled_count': enabled_count,
            'personal': IntegrationService.personal_status(
                selected, request.org.members.count()),
            'user_connected': IntegrationService.is_connected_for(
                selected, request.user, lane='personal'),
            'shared_connected': IntegrationService.is_connected_for(
                selected, request.user, lane='shared'),
        }


class EnableView(OrgConsoleView):
    """Turn an app on for the org — catalogue + policy, no OAuth."""

    def post(self, request):
        slug = request.POST.get('toolkit', '')
        IntegrationService.enable(request.org, request.user, slug)
        return redirect_to(request, f'/org/integrations/?tab=enabled&app={slug}')


class ConnectView(OrgConsoleView):
    """Start OAuth for one lane. Enables the app first if needed."""

    def post(self, request):
        slug = request.POST.get('toolkit', '')
        lane = _lane(request.POST.get('lane') or request.POST.get('mode'))
        integration = IntegrationService.enable(request.org, request.user, slug)

        if lane == IntegrationTool.Lane.SHARED:
            IntegrationService.enable_shared(integration)

        callback = request.build_absolute_uri(
            f'/org/integrations/callback/?toolkit={slug}&lane={lane}')
        try:
            url = IntegrationService.start_connect(
                request.org, slug, callback,
                user=request.user, lane=lane,
            )
        except Exception:
            return redirect_to(
                request,
                f'/org/integrations/?tab=enabled&app={slug}&lane={lane}')
        return redirect_to(request, url)


class ConnectCallbackView(OrgConsoleView):
    def get(self, request):
        slug = request.GET.get('toolkit', '') or request.GET.get('appName', '')
        lane = _lane(request.GET.get('lane'))
        integration = _selected(request.org, slug)
        if integration is not None:
            IntegrationService.mark_connected(
                integration,
                request.GET.get('connectedAccountId', '')
                or request.GET.get('connected_account_id', ''),
                request.user,
                lane=lane,
            )
        next_url = (request.GET.get('next') or '').strip()
        if next_url.startswith('/') and not next_url.startswith('//'):
            return redirect_to(request, next_url)
        return redirect_to(
            request,
            f'/org/integrations/?tab=enabled&app={slug}&lane={lane}')


class ModeView(OrgConsoleView):
    """Turn Personal or Shared on/off for an app."""

    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        data = ConnectionOptionSchema.from_post(request)
        IntegrationService.set_connection_option(
            integration, data.option, data.enable)
        return redirect_to(
            request,
            f'/org/integrations/?tab=enabled&app={integration.toolkit_slug}'
            f'&lane={data.option}',
        )


class DisconnectView(OrgConsoleView):
    """Revoke one lane at Composio and clear local credentials for that lane."""

    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        lane = _lane(request.POST.get('lane') or request.POST.get('mode'))
        user = None
        if lane == IntegrationTool.Lane.PERSONAL:
            user_id = request.POST.get('user')
            user = (User.objects.filter(pk=user_id).first()
                    if user_id else request.user)
        IntegrationService.disconnect(integration, user=user, lane=lane)
        return redirect_to(
            request,
            f'/org/integrations/?tab=enabled&app={integration.toolkit_slug}'
            f'&lane={lane}',
        )


class ToolToggleView(OrgConsoleView):
    def post(self, request, tool_id):
        tool = get_object_or_404(IntegrationTool, pk=tool_id, integration__org=request.org)
        IntegrationService.set_tool_enabled(tool, request.POST.get('enabled') == 'true')
        return render(request, f'{PARTIALS}tool_row.html', {
            'tool': tool, 'selected': tool.integration,
            'approval_choices': Approval.choices,
            'enabled_count': tool.integration.tools.filter(
                lane=tool.lane, is_enabled=True).count(),
            'pane_lane': tool.lane,
        })


class ToolApprovalView(OrgConsoleView):
    def post(self, request, tool_id):
        tool = get_object_or_404(IntegrationTool, pk=tool_id, integration__org=request.org)
        IntegrationService.set_tool_approval(tool, request.POST.get('approval', 0))
        return render(request, f'{PARTIALS}tool_row.html', {
            'tool': tool, 'selected': tool.integration,
            'approval_choices': Approval.choices,
            'enabled_count': tool.integration.tools.filter(
                lane=tool.lane, is_enabled=True).count(),
            'pane_lane': tool.lane,
        })


class AvailabilityView(OrgConsoleView):
    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        availability = request.POST.get('availability', Integration.Availability.ALL)
        teams = Team.objects.filter(org=request.org, pk__in=request.POST.getlist('teams'))
        IntegrationService.set_availability(integration, availability, teams)
        lane = _lane(request.POST.get('lane') or request.GET.get('lane'))
        return redirect_to(
            request,
            f'/org/integrations/?tab=enabled&app={integration.toolkit_slug}'
            f'&lane={lane}',
        )


class SelectAllView(OrgConsoleView):
    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        data = LaneSelectAllSchema.from_post(request)
        IntegrationService.set_lane_enabled(integration, data.lane, data.enabled)
        return redirect_to(
            request,
            f'/org/integrations/?tab=enabled&app={integration.toolkit_slug}'
            f'&lane={data.lane}',
        )


class ActionPolicyAddView(OrgConsoleView):
    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        lane = _lane(request.POST.get('lane'))
        slug = (request.POST.get('action_slug') or '').strip()
        approval = int(request.POST.get('approval') or Approval.TEAM_MEMBER)
        if slug:
            IntegrationService.add_action_policy(
                integration, slug, approval=approval)
        ctx = _policy_pane_context(request, integration, lane=lane)
        return render(request, f'{PARTIALS}sensitive_actions.html', ctx)


class ActionPolicyApprovalView(OrgConsoleView):
    def post(self, request, policy_id):
        policy = get_object_or_404(
            IntegrationActionPolicy, pk=policy_id, integration__org=request.org)
        approval = int(request.POST.get('approval') or Approval.TEAM_MEMBER)
        updated = IntegrationService.set_action_policy_approval(policy, approval)
        if updated is None:
            ctx = _policy_pane_context(
                request, policy.integration,
                lane=_lane(request.POST.get('lane')))
            return render(request, f'{PARTIALS}sensitive_actions.html', ctx)
        return render(request, f'{PARTIALS}policy_row.html', {
            'policy': updated,
            'selected': updated.integration,
            'approval_choices': Approval.choices,
        })


class ActionPolicyRemoveView(OrgConsoleView):
    def post(self, request, policy_id):
        policy = get_object_or_404(
            IntegrationActionPolicy, pk=policy_id, integration__org=request.org)
        integration = policy.integration
        lane = _lane(request.POST.get('lane'))
        IntegrationService.remove_action_policy(integration, policy.action_slug)
        ctx = _policy_pane_context(request, integration, lane=lane)
        return render(request, f'{PARTIALS}sensitive_actions.html', ctx)
