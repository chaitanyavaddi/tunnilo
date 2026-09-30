"""The organization console — everything an org admin owns.

Lives in `dashboard` rather than in `orgs` for the reason the settings page
already does: these screens read across teams, agents, runs and integrations at
once, and `orgs` is an entity app that is not allowed to import them
(import-linter, layered contract).
"""
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from agents.models import Agent
from chats.models import ChatRun
from core.mixins import OrgMemberRequiredMixin
from events.commands import EventService
from orgs.models import OrgMember
from orgs.rules import is_org_admin
from teams.models import Team, TeamMember
from integrations.service import IntegrationService
from tools.models import AccessRequest, Approval, Integration, IntegrationTool
from utils.view_helper import htmx, redirect_to


def _guard(request):
    if not is_org_admin(request.user, request.org):
        raise PermissionDenied('Only an org admin can open the organization console.')


def _counts(org):
    """The sidebar's badges. One query each, and they are all small."""
    return {
        'teams': Team.objects.filter(org=org).count(),
        'members': OrgMember.objects.filter(org=org).count(),
        'attention': Integration.objects.filter(
            org=org, status=Integration.Status.RECONNECT).count(),
        'requests': AccessRequest.objects.filter(
            org=org, status=AccessRequest.Status.PENDING).count(),
    }


class OrgConsoleView(OrgMemberRequiredMixin, View):
    """Shared setup for every console screen: the admin gate and the sidebar
    counts, so no page has to remember either."""
    active = ''
    title = ''

    def dispatch(self, request, *args, **kwargs):
        if getattr(request, 'org', None) is not None and request.user.is_authenticated:
            _guard(request)
        return super().dispatch(request, *args, **kwargs)

    def context(self, request, **extra):
        return {
            'active': self.active,
            'title': self.title,
            'counts': _counts(request.org),
            **extra,
        }


def _teams_for_org(org):
    """Teams with the columns the org console tables show.

    One pass for memberships so the overview and the Teams page share the
    same enrichment without an N+1 per row.
    """
    teams = list(
        Team.objects.filter(org=org)
        .annotate(
            member_count=Count('members', distinct=True),
            agent_count=Count('agents', distinct=True),
            live_count=Count('agents', filter=Q(agents__status=Agent.Status.LIVE), distinct=True),
        )
        .order_by('name')
    )
    by_team = {}
    for member in (TeamMember.objects.filter(team__org=org)
                   .select_related('user', 'team').order_by('-role', 'user__name')):
        by_team.setdefault(member.team_id, []).append(member)
    for team in teams:
        roster = by_team.get(team.pk, [])
        admin = next((m for m in roster if m.role == TeamMember.Role.ADMIN), None)
        team.admin_name = admin.user.display_name if admin else '—'
        team.avatars = [m.user for m in roster[:3]]
        team.run_count = ChatRun.objects.filter(agent__team=team).count()
    return teams


class OverviewView(OrgConsoleView):
    active, title = 'overview', 'Overview'

    def get(self, request):
        org = request.org
        teams = _teams_for_org(org)

        integrations = list(IntegrationService.for_org(org))
        enabled_tools = IntegrationTool.objects.filter(
            integration__org=org, is_enabled=True).count()

        return render(request, 'pages/org/overview.html', self.context(
            request,
            teams=teams,
            member_count=OrgMember.objects.filter(org=org).count(),
            agent_count=Agent.objects.filter(org=org).count(),
            live_agent_count=Agent.objects.filter(org=org, status=Agent.Status.LIVE).count(),
            run_count=ChatRun.objects.filter(org=org).count(),
            integrations=integrations,
            enabled_tools=enabled_tools,
            attention=self._attention(org),
        ))

    def _attention(self, org):
        """Things that are waiting on this admin, newest first.

        Only three kinds, because a list that includes everything is a list
        nobody reads: an app that stopped working, someone asking for access,
        and an invitation that was never accepted.
        """
        rows = []
        for integration in Integration.objects.filter(org=org, status=Integration.Status.RECONNECT):
            rows.append({
                'kind': 'reconnect', 'icon': 'warning', 'tone': 'amber',
                'title': f'{integration.name} needs reconnecting',
                'note': 'Agents using it will fail until it is fixed',
                'action': 'Reconnect',
                'href': f'/org/integrations/?app={integration.toolkit_slug}',
            })
        for request_row in (AccessRequest.objects
                            .filter(org=org, status=AccessRequest.Status.PENDING)
                            .select_related('requested_by', 'team', 'integration', 'tool')[:5]):
            what = request_row.integration.name if request_row.integration else request_row.toolkit_slug
            where = f' in {request_row.team.name}' if request_row.team else ''
            rows.append({
                'kind': 'request', 'icon': 'sparkle', 'tone': 'ivory',
                'title': f'{request_row.requested_by.display_name} asked for {what}{where}',
                'note': request_row.note or (request_row.tool.name if request_row.tool else 'Access request'),
                'action': 'Review',
                'href': '/org/approvals/',
            })
        return rows


class TeamsView(OrgConsoleView):
    """The org-level teams list — stays in the org console shell.

    `/teams/` used to render this inside the team app shell, which lit a rail
    team and swapped the sidebar to Home/Tasks. The sidebar's Teams item has
    to stay at the org level; this is that page.
    """
    active, title = 'teams', 'Teams'

    def get(self, request):
        return render(request, 'pages/org/teams.html', self.context(
            request, teams=_teams_for_org(request.org)))


class MembersView(OrgConsoleView):
    active, title = 'members', 'Members'

    def get(self, request):
        members = (OrgMember.objects.filter(org=request.org)
                   .select_related('user')
                   .annotate(team_count=Count('user__team_memberships', distinct=True))
                   .order_by('user__name'))
        return render(request, 'pages/org/members.html', self.context(
            request, members=members))


class ApprovalsView(OrgConsoleView):
    active, title = 'approvals', 'Approvals'

    def get(self, request):
        requests = (AccessRequest.objects.filter(org=request.org)
                    .select_related('requested_by', 'team', 'integration', 'tool', 'decided_by'))
        return render(request, 'pages/org/approvals.html', self.context(
            request,
            pending=[r for r in requests if r.status == AccessRequest.Status.PENDING],
            decided=[r for r in requests if r.status != AccessRequest.Status.PENDING][:20],
        ))

    def post(self, request):
        row = get_object_or_404(AccessRequest, pk=request.POST.get('request'), org=request.org)
        IntegrationService.decide_request(
            row, request.POST.get('decision') == 'approve', request.user)
        return redirect_to(request, '/org/approvals/')


class AuditView(OrgConsoleView):
    active, title = 'audit', 'Audit log'

    def get(self, request):
        return render(request, 'pages/org/audit.html', self.context(
            request, events=EventService.recent(request.org)[:100]))


class OpsView(OrgConsoleView):
    """Org-scoped task journey + queue visibility (this workspace only)."""
    active, title = 'ops', 'Ops'

    def get(self, request):
        from ops.views import build_ops_context

        ctx = build_ops_context(
            request,
            org_id=request.org.pk,
            org_locked=True,
            form_action=reverse('org_ops'),
            stream_url=reverse('org_ops_stream'),
        )
        return render(request, 'pages/ops/org.html', self.context(request, **ctx))


class OpsStreamView(OrgConsoleView):
    """Live SSE for the org Ops page."""
    active, title = 'ops', 'Ops'

    def get(self, request):
        from ops.views import build_ops_context, stream_ops

        ctx = build_ops_context(
            request,
            org_id=request.org.pk,
            org_locked=True,
            form_action=reverse('org_ops'),
            stream_url=reverse('org_ops_stream'),
        )
        return stream_ops(request, ctx)


class BillingView(OrgConsoleView):
    active, title = 'billing', 'Billing and plan'

    def get(self, request):
        return render(request, 'pages/org/billing.html', self.context(request))
