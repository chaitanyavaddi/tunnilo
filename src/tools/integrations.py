"""Connecting apps, and working out who may use what.

The permission model is three layers deep — organization, team, operation —
and the two rules that make it predictable live in `resolve()`: access is the
intersection, approval is the maximum. Everything else here is bookkeeping
around those two sentences.
"""
from dataclasses import dataclass

from django.utils import timezone

from tools import composio_api
from tools.models import (
    DEFAULT_APPROVAL, AccessRequest, Approval, Integration, IntegrationTool,
    PersonalConnection, Risk, TeamIntegrationTool,
)

# The board's category rail. Composio publishes ~800 category ids, many of them
# duplicates of each other at different casings, which is a scroll trap rather
# than a filter. These eleven are the ones worth offering, and every id here was
# checked against the live endpoint.
BROWSE_CATEGORIES = [
    ('communication',    'Communication'),
    ('productivity',     'Productivity'),
    ('developer-tools',  'Developer tools'),
    ('crm',              'CRM'),
    ('customer-support', 'Customer support'),
    ('hr',               'HR'),
    ('finance',          'Finance'),
    ('marketing',        'Marketing'),
    ('storage',          'Storage'),
    ('design',           'Design'),
    ('security',         'Security'),
]


@dataclass(frozen=True)
class Grant:
    """What one layer's question got answered with, and by whom.

    `source` is carried so the UI can say *why* — a locked select that does not
    explain itself is the thing that makes people file tickets.
    """
    allowed: bool
    approval: int
    source: str           # 'organization' | 'team' | 'operation'
    reason: str = ''

    @property
    def approval_label(self):
        return Approval(self.approval).label


class IntegrationService:

    # ── Connecting ──────────────────────────────────────────────────

    @staticmethod
    def catalogue(*, search='', category='', cursor='', connected_slugs=()):
        """One page of Composio's toolkits, marked up with what this org has
        already connected."""
        page = composio_api.toolkits(search=search, category=category, cursor=cursor)
        for row in page['items']:
            row['connected'] = row['slug'] in connected_slugs
        return page

    @staticmethod
    def create(org, user, toolkit_slug, *, mode=Integration.Mode.SHARED):
        """The row for an app, made before the OAuth round-trip rather than
        after it, so a connection that is half-finished is still visible and
        can be retried instead of vanishing."""
        meta = composio_api.toolkit(toolkit_slug) or {}
        integration, _ = Integration.objects.update_or_create(
            org=org, toolkit_slug=toolkit_slug,
            defaults={
                'name': meta.get('name') or toolkit_slug.title(),
                'logo': meta.get('logo', ''),
                'description': meta.get('description', ''),
                'category': meta.get('category', ''),
                'version': meta.get('version', ''),
                'tools_count': meta.get('tools_count') or 0,
                'mode': mode,
                'connected_by': user,
            },
        )
        IntegrationService.sync_tools(integration)
        return integration

    @staticmethod
    def mark_connected(integration, connected_account_id='', user=None):
        integration.status = Integration.Status.CONNECTED
        integration.connected_account_id = connected_account_id or integration.connected_account_id
        integration.connected_at = timezone.now()
        if user is not None:
            integration.connected_by = user
        integration.save(update_fields=[
            'status', 'connected_account_id', 'connected_at', 'connected_by', 'updated_at'])
        return integration

    @staticmethod
    def sync_tools(integration):
        """Pull the toolkit's actions in and give each one a risk and a
        starting approval.

        Only new slugs are written. An org admin who has reclassified a tool or
        raised its approval keeps that through a resync — the catalogue is
        Composio's, but the policy on it is ours.
        """
        page = composio_api.tools(integration.toolkit_slug)
        known = set(integration.tools.values_list('slug', flat=True))
        fresh = []
        for position, row in enumerate(page['items']):
            if row['slug'] in known:
                continue
            risk = row['risk']
            fresh.append(IntegrationTool(
                integration=integration, slug=row['slug'], name=row['name'],
                description=row['description'], risk=risk,
                approval=DEFAULT_APPROVAL[Risk(risk)], position=position,
            ))
        if fresh:
            IntegrationTool.objects.bulk_create(fresh)
        integration.tools_count = page['total'] or integration.tools.count()
        integration.save(update_fields=['tools_count', 'updated_at'])
        return integration

    # ── Reading ─────────────────────────────────────────────────────

    @staticmethod
    def for_org(org):
        """Annotated with the enabled count rather than letting the template
        count `tools.all` — the table shows "8 of 24" on every row, and a
        filter doing that in the template is one pass over every tool of every
        app on every render."""
        from django.db.models import Count, Q
        return (Integration.objects.filter(org=org)
                .annotate(enabled_tools=Count('tools', filter=Q(tools__is_enabled=True)))
                .prefetch_related('teams', 'personal_connections'))

    @staticmethod
    def for_team(team):
        """Integrations an org has made available to this team — 'all teams',
        or named explicitly."""
        return (Integration.objects
                .filter(org=team.org, status=Integration.Status.CONNECTED)
                .filter(models_q_available_to(team))
                .prefetch_related('tools')
                .distinct())

    # ── The two rules ───────────────────────────────────────────────

    @staticmethod
    def resolve(tool, *, team=None, operation_approval=None):
        """Access is the intersection, approval is the maximum.

        Called with whichever layers apply: the org page passes neither team
        nor operation, a team page passes its team, a tool card passes both.
        The answer always names the layer that decided it, because a control
        the user cannot move has to say who moved it.
        """
        if not tool.is_enabled:
            return Grant(False, tool.approval, 'organization',
                         'Not enabled by the organization')

        approval, source = tool.approval, 'organization'

        if team is not None:
            if not IntegrationService._available_to(tool.integration, team):
                return Grant(False, approval, 'organization',
                             f'{tool.integration.name} is not available to {team.name}')
            policy = next((p for p in tool.team_policies.all() if p.team_id == team.pk), None)
            if policy is not None:
                if not policy.is_enabled:
                    return Grant(False, approval, 'team',
                                 f'Turned off for {team.name}')
                if policy.approval is not None and policy.approval > approval:
                    approval, source = policy.approval, 'team'

        if operation_approval is not None and operation_approval > approval:
            approval, source = operation_approval, 'operation'

        return Grant(True, approval, source)

    @staticmethod
    def _available_to(integration, team):
        if integration.availability == Integration.Availability.ALL:
            return True
        return any(t.pk == team.pk for t in integration.teams.all())

    # ── Writing ─────────────────────────────────────────────────────

    @staticmethod
    def set_tool_enabled(tool, enabled):
        tool.is_enabled = bool(enabled)
        tool.save(update_fields=['is_enabled'])
        return tool

    @staticmethod
    def set_tool_approval(tool, approval):
        tool.approval = int(approval)
        tool.save(update_fields=['approval'])
        return tool

    @staticmethod
    def set_availability(integration, availability, teams=()):
        integration.availability = availability
        integration.save(update_fields=['availability', 'updated_at'])
        if availability == Integration.Availability.SELECTED:
            integration.teams.set(teams)
        else:
            integration.teams.clear()
        return integration

    @staticmethod
    def set_team_tool(team, tool, *, enabled=None, approval=None):
        """A team's narrowing. Refuses to record anything looser than the org
        already allows — the clamp is enforced here rather than trusted to the
        form, because the same call is reachable from the API."""
        policy, _ = TeamIntegrationTool.objects.get_or_create(team=team, tool=tool)
        if enabled is not None:
            policy.is_enabled = bool(enabled)
        if approval is not None:
            policy.approval = max(int(approval), tool.approval)
        policy.save()
        return policy

    @staticmethod
    def request_access(org, user, *, team=None, integration=None, tool=None,
                       toolkit_slug='', note=''):
        return AccessRequest.objects.create(
            org=org, team=team, integration=integration, tool=tool,
            toolkit_slug=toolkit_slug, note=note, requested_by=user,
        )

    @staticmethod
    def decide_request(request, approved, by):
        if request.status != AccessRequest.Status.PENDING:
            return request
        request.status = (AccessRequest.Status.APPROVED if approved
                          else AccessRequest.Status.DECLINED)
        request.decided_by = by
        request.decided_at = timezone.now()
        request.save(update_fields=['status', 'decided_by', 'decided_at'])
        if approved and request.tool_id:
            IntegrationService.set_tool_enabled(request.tool, True)
            if request.team_id:
                IntegrationService.set_team_tool(request.team, request.tool, enabled=True)
        return request

    # ── Personal connections ────────────────────────────────────────

    @staticmethod
    def personal_status(integration, org_member_count):
        """'6 of 8 connected' for the detail pane."""
        connected = integration.personal_connections.count()
        return {'connected': connected, 'total': org_member_count}

    @staticmethod
    def is_connected_for(integration, user):
        if integration.mode == Integration.Mode.SHARED:
            return integration.status == Integration.Status.CONNECTED
        return PersonalConnection.objects.filter(
            integration=integration, user=user).exists()


def models_q_available_to(team):
    """`availability='all'` OR this team named — kept out of the method body so
    the query reads as one expression at the call site."""
    from django.db.models import Q
    return Q(availability=Integration.Availability.ALL) | Q(teams=team)
