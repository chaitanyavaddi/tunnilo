"""The Integrations console: browse 1,562 apps, connect one, decide what its
tools may do and who may do it.

Browsing goes straight to Composio on every request — the catalogue is theirs,
it is far too big to mirror, and search has to be live. Only a connected app's
own tools become rows here, because those are what policy hangs off.
"""
from django.shortcuts import get_object_or_404, render
from django.views import View

from dashboard.org_views import OrgConsoleView
from teams.models import Team
from tools import composio_api
from tools.integrations import BROWSE_CATEGORIES, IntegrationService
from tools.models import Approval, Integration, IntegrationTool
from utils.view_helper import htmx, redirect_to

PARTIALS = 'partials/org/'


def _selected(org, slug):
    if not slug:
        return None
    return (Integration.objects.filter(org=org, toolkit_slug=slug)
            .prefetch_related('tools', 'teams', 'personal_connections').first())


class IntegrationsView(OrgConsoleView):
    """Both tabs and the detail pane, from one URL.

    `?tab=browse|connected`, `?app=<slug>` for the pane, `?q=` and `?category=`
    for the catalogue. State in the query string, same as every other screen
    here — a copied link opens on the app you were looking at.
    """
    active, title = 'integrations', 'Integrations'

    def get(self, request):
        org = request.org
        tab = request.GET.get('tab') or 'connected'
        connected = list(IntegrationService.for_org(org))
        connected_slugs = {row.toolkit_slug for row in connected}

        selected = _selected(org, request.GET.get('app', ''))
        if selected is None and tab == 'connected' and connected:
            selected = _selected(org, connected[0].toolkit_slug)

        context = self.context(
            request,
            tab=tab,
            tab_options=[
                {'value': 'connected', 'label': 'Connected'},
                {'value': 'browse', 'label': 'Browse 1,500+ apps'},
            ],
            show_options=[
                {'value': 'enabled', 'label': 'Enabled'},
                {'value': 'all', 'label': 'All'},
            ],
            integrations=connected,
            connected_count=len(connected),
            selected=selected,
            teams=list(Team.objects.filter(org=org).order_by('name')),
            approval_choices=Approval.choices,
            categories=BROWSE_CATEGORIES,
        )
        context.update(self._pane(request, selected))

        if tab == 'browse':
            context.update(self._browse(request, connected_slugs))
        else:
            context.update(self._connected_filters(connected, request))

        # htmx asks for one region at a time: the catalogue grid as you search,
        # the pane as you pick an app. A full render would swap the sidebar and
        # the topbar back over themselves for no reason.
        target = request.GET.get('partial', '')
        if htmx(request) and target:
            return render(request, f'{PARTIALS}{target}.html', context)
        return render(request, 'pages/org/integrations.html', context)

    def _browse(self, request, connected_slugs):
        try:
            page = IntegrationService.catalogue(
                search=request.GET.get('q', ''),
                category=request.GET.get('category', ''),
                cursor=request.GET.get('cursor', ''),
                connected_slugs=connected_slugs,
            )
        except composio_api.ComposioApiError as exc:
            return {'catalogue': [], 'catalogue_error': str(exc), 'catalogue_total': 0}
        return {
            'catalogue': page['items'],
            'catalogue_total': page['total'],
            'catalogue_cursor': page['cursor'],
            'catalogue_error': '',
        }

    def _connected_filters(self, connected, request):
        """The category chips above the connected table — counted from what is
        actually connected, not from the catalogue."""
        counts = {}
        for row in connected:
            counts[row.category] = counts.get(row.category, 0) + 1
        chips = [{'key': k, 'label': k or 'Uncategorised', 'count': v}
                 for k, v in sorted(counts.items()) if k]
        active = request.GET.get('category', '')
        if active:
            connected = [row for row in connected if row.category == active]
        return {'chips': chips, 'active_chip': active, 'integrations': connected}

    def _pane(self, request, selected):
        if selected is None:
            return {'pane_tools': [], 'pane_tab': 'tools'}
        show = request.GET.get('show', 'all')
        tools = list(selected.tools.all())
        if show == 'enabled':
            tools = [t for t in tools if t.is_enabled]
        query = request.GET.get('tq', '').strip().lower()
        if query:
            tools = [t for t in tools
                     if query in t.name.lower() or query in t.slug.lower()]
        return {
            'pane_tools': tools,
            'pane_tab': request.GET.get('pane', 'tools'),
            'pane_show': show,
            'pane_query': request.GET.get('tq', ''),
            'enabled_count': selected.tools.filter(is_enabled=True).count(),
            'personal': IntegrationService.personal_status(
                selected, request.org.members.count()),
        }


class ConnectView(OrgConsoleView):
    """Start an app's OAuth. The row is written first so a connection that is
    abandoned halfway is visible and retryable instead of invisible."""

    def post(self, request):
        slug = request.POST.get('toolkit', '')
        mode = request.POST.get('mode', Integration.Mode.SHARED)
        integration = IntegrationService.create(request.org, request.user, slug, mode=mode)

        from tools.composio_service import ComposioService
        callback = request.build_absolute_uri('/org/integrations/callback/')
        try:
            url = ComposioService.start_connect(request.org, slug, callback)
        except Exception:
            # The row survives; the pane shows it as still connecting and the
            # admin can try again. Losing it here would leave the tools we just
            # synced orphaned.
            return redirect_to(request, f'/org/integrations/?app={slug}')
        return redirect_to(request, url)


class ConnectCallbackView(OrgConsoleView):
    def get(self, request):
        slug = request.GET.get('toolkit', '') or request.GET.get('appName', '')
        integration = _selected(request.org, slug)
        if integration is not None:
            IntegrationService.mark_connected(
                integration, request.GET.get('connectedAccountId', ''), request.user)
        return redirect_to(request, f'/org/integrations/?app={slug}')


class ToolToggleView(OrgConsoleView):
    """One checkbox in the tools table. Returns the row it changed, so the
    header count and the row's own state stay in step without a reload."""

    def post(self, request, tool_id):
        tool = get_object_or_404(IntegrationTool, pk=tool_id, integration__org=request.org)
        IntegrationService.set_tool_enabled(tool, request.POST.get('enabled') == 'true')
        return render(request, f'{PARTIALS}tool_row.html', {
            'tool': tool, 'selected': tool.integration,
            'approval_choices': Approval.choices,
            'enabled_count': tool.integration.tools.filter(is_enabled=True).count(),
        })


class ToolApprovalView(OrgConsoleView):
    def post(self, request, tool_id):
        tool = get_object_or_404(IntegrationTool, pk=tool_id, integration__org=request.org)
        IntegrationService.set_tool_approval(tool, request.POST.get('approval', 0))
        return render(request, f'{PARTIALS}tool_row.html', {
            'tool': tool, 'selected': tool.integration,
            'approval_choices': Approval.choices,
            'enabled_count': tool.integration.tools.filter(is_enabled=True).count(),
        })


class AvailabilityView(OrgConsoleView):
    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        availability = request.POST.get('availability', Integration.Availability.ALL)
        teams = Team.objects.filter(org=request.org, pk__in=request.POST.getlist('teams'))
        IntegrationService.set_availability(integration, availability, teams)
        return redirect_to(request, f'/org/integrations/?app={integration.toolkit_slug}')


class SelectAllView(OrgConsoleView):
    """Every tool in one app on or off at once. Enabling 874 GitHub actions row
    by row is not a workflow anyone should have to perform."""

    def post(self, request, integration_id):
        integration = get_object_or_404(Integration, pk=integration_id, org=request.org)
        integration.tools.update(is_enabled=request.POST.get('enabled') == 'true')
        return redirect_to(request, f'/org/integrations/?app={integration.toolkit_slug}')
