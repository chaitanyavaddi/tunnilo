"""Enable apps, connect accounts, and work out who may use what.

Enable ≠ connect. Enabling pulls the tool catalogue and hangs our policy on
it (which tools, which teams, which approval). Connecting is the OAuth
round-trip that gives agents credentials to run. Catalogue calls go through
`core.composio`; execution still goes through the CrewAI provider.

The permission model is three layers — organization, team, operation — and
the two rules that make it predictable live in `resolve()`: access is the
intersection, approval is the maximum.
"""
from dataclasses import dataclass

from django.utils import timezone

from core import composio
from tools.models import (
    AccessRequest, Approval, Integration, IntegrationActionPolicy,
    IntegrationTool, PersonalConnection, Risk, TeamIntegrationTool, Tool,
)


@dataclass(frozen=True)
class Grant:
    """What one layer's question got answered with, and by whom."""
    allowed: bool
    approval: int
    source: str           # 'organization' | 'team' | 'operation'
    reason: str = ''

    @property
    def approval_label(self):
        return Approval(self.approval).label


@dataclass(frozen=True)
class TeamAppRow:
    """One app on the team's Integrations board — never setattr on Integration."""
    integration: object
    enabled_tools: int
    org_enabled_tools: int
    user_connected: bool
    shared_connected: bool

    @property
    def usable(self):
        return self.user_connected or self.shared_connected


@dataclass(frozen=True)
class TeamToolRow:
    """One org-enabled tool narrowed for a team."""
    tool: object
    team_enabled: bool
    team_approval: int
    grant: Grant


class IntegrationService:

    # ── Enable (policy, no OAuth) ───────────────────────────────────

    @staticmethod
    def catalogue(*, search='', category='', cursor='', limit=30, enabled_slugs=()):
        """One page of Composio's toolkits, marked with what this org enabled."""
        page = composio.toolkits(
            search=search, category=category, cursor=cursor, limit=limit)
        for row in page['items']:
            row['enabled'] = row['slug'] in enabled_slugs
            # Legacy key some templates still read.
            row['connected'] = row['enabled']
        return page

    @staticmethod
    def categories():
        """Primary Composio categories with live toolkit counts for the rail."""
        return composio.categories(primary_only=True, with_counts=True)

    @staticmethod
    def enable(org, user, toolkit_slug, *, mode=Integration.Mode.PERSONAL):
        """Turn an app on for the org: sync its tools, no OAuth yet.

        Creates the Integration row and the composio Tool stub operations
        attach to. Status is ENABLED until someone connects an account.
        Default mode is personal — each person connects their own account.
        """
        meta = composio.toolkit(toolkit_slug) or {}
        integration, created = Integration.objects.get_or_create(
            org=org, toolkit_slug=toolkit_slug,
            defaults={
                'name': meta.get('name') or toolkit_slug.title(),
                'logo': meta.get('logo', ''),
                'description': meta.get('description', ''),
                'category': meta.get('category', '') or meta.get('category_label', ''),
                'version': meta.get('version', ''),
                'tools_count': meta.get('tools_count') or 0,
                'mode': mode,
                'status': Integration.Status.ENABLED,
                'connected_by': user,
            },
        )
        if not created:
            # Refresh catalogue metadata; do not clobber mode/status/credentials.
            integration.name = meta.get('name') or integration.name
            integration.logo = meta.get('logo', '') or integration.logo
            integration.description = meta.get('description', '') or integration.description
            integration.category = (
                meta.get('category', '') or meta.get('category_label', '')
                or integration.category)
            integration.version = meta.get('version', '') or integration.version
            if meta.get('tools_count'):
                integration.tools_count = meta['tools_count']
            integration.save()

        IntegrationService.sync_tools(integration)
        IntegrationService._ensure_tool_stub(org, user, integration)
        return integration

    # Back-compat name used by older connect views.
    create = enable

    @staticmethod
    def _ensure_tool_stub(org, user, integration):
        """Operations still attach a tools.Tool row (composio stub). Keep one
        per enabled toolkit so the operation editor can pick the app."""
        tool, created = Tool.objects.update_or_create(
            org=org, slug=f'composio-{integration.toolkit_slug}',
            defaults={
                'kind': Tool.Kind.COMPOSIO,
                'is_active': True,
                'config': {'toolkit_slug': integration.toolkit_slug},
                'name': integration.name,
                'description': (
                    f'{integration.name}, enabled through Integrations.'
                ),
            },
        )
        if created:
            tool.created_by = user
            tool.save(update_fields=['created_by', 'updated_at'])
        return tool

    @staticmethod
    def sync_tools(integration, *, lane=IntegrationTool.Lane.PERSONAL):
        """Pull every action for the toolkit into one lane's catalogue rows.

        New slugs are written open (enabled, no approval). Sparse approval
        lives on IntegrationActionPolicy. Slugs Composio no longer returns
        are disabled, stripped from operation pins, and mark matching
        policies orphaned.
        """
        known = set(
            integration.tools.filter(lane=lane).values_list('slug', flat=True))
        live, fresh, position, cursor, total = set(), [], 0, '', 0
        while True:
            page = composio.tools(integration.toolkit_slug, cursor=cursor, limit=100)
            total = page['total'] or total
            for row in page['items']:
                live.add(row['slug'])
                if row['slug'] not in known:
                    risk = row['risk']
                    fresh.append(IntegrationTool(
                        integration=integration, lane=lane,
                        slug=row['slug'], name=row['name'],
                        description=row['description'], risk=risk,
                        approval=Approval.NONE, is_enabled=True,
                        position=position,
                    ))
                    known.add(row['slug'])
                position += 1
            cursor = page['cursor']
            if not cursor:
                break
        if fresh:
            IntegrationTool.objects.bulk_create(fresh)
        # Policies whose slug returned to the catalogue are no longer orphaned.
        if live:
            IntegrationActionPolicy.objects.filter(
                integration=integration, action_slug__in=live, orphaned=True,
            ).update(orphaned=False)
        stale = known - live
        if stale:
            IntegrationService._retire_stale_tools(integration, lane, stale)
        # tools_count is the catalogue size, not a per-lane count.
        if lane == IntegrationTool.Lane.PERSONAL:
            integration.tools_count = total or integration.tools.filter(
                lane=lane).count()
            integration.save(update_fields=['tools_count', 'updated_at'])
        return integration

    @staticmethod
    def _retire_stale_tools(integration, lane, stale_slugs):
        """Turn off vanished catalogue rows and drop them from operations."""
        from agents.models import OperationTool
        from tools.models import Tool

        IntegrationTool.objects.filter(
            integration=integration, lane=lane, slug__in=stale_slugs,
        ).update(is_enabled=False)

        IntegrationActionPolicy.objects.filter(
            integration=integration, action_slug__in=stale_slugs,
        ).update(orphaned=True)

        stub = Tool.objects.filter(
            org=integration.org,
            slug=f'composio-{integration.toolkit_slug}',
            kind=Tool.Kind.COMPOSIO,
        ).first()
        if stub is None:
            return
        for link in OperationTool.objects.filter(tool=stub):
            # None = "all actions" — leave that to the runtime strip/retry.
            if link.action_slugs is None:
                continue
            kept = [s for s in link.action_slugs if s not in stale_slugs]
            if kept != link.action_slugs:
                link.action_slugs = kept
                link.save(update_fields=['action_slugs'])

    # ── Connect / disconnect (OAuth credentials) ────────────────────

    @staticmethod
    def start_connect(org, toolkit_slug, callback_url, *, user=None, lane='personal'):
        """OAuth Connect Link. Personal binds to `user`; shared to the org."""
        return composio.start_connect(
            org, toolkit_slug, callback_url, user=user, mode=lane)

    @staticmethod
    def mark_connected(integration, connected_account_id='', user=None, *, lane='personal'):
        """Record a finished OAuth for one lane. Never touches the other lane."""
        now = timezone.now()
        account_id = connected_account_id or ''

        if lane == IntegrationTool.Lane.SHARED or lane == 'shared':
            integration.connected_account_id = account_id or integration.connected_account_id
            integration.connected_at = now
            if user is not None:
                integration.connected_by = user
            integration.shared_enabled = True
            integration.status = Integration.Status.CONNECTED
            integration.save(update_fields=[
                'connected_account_id', 'connected_at', 'connected_by',
                'shared_enabled', 'status', 'updated_at',
            ])
            return integration

        if user is None:
            return integration
        PersonalConnection.objects.update_or_create(
            integration=integration, user=user,
            defaults={
                'connected_account_id': account_id,
                'connected_at': now,
            },
        )
        integration.status = Integration.Status.CONNECTED
        if not integration.connected_by_id:
            integration.connected_by = user
        integration.save(update_fields=['status', 'connected_by', 'updated_at'])
        return integration

    @staticmethod
    def disconnect(integration, *, user=None, lane='personal'):
        """Revoke one lane's credentials. The other lane is untouched."""
        if lane == 'shared':
            if integration.connected_account_id:
                try:
                    composio.revoke(integration.connected_account_id)
                except composio.ComposioError:
                    pass
            integration.connected_account_id = ''
            integration.connected_at = None
            integration.save(update_fields=[
                'connected_account_id', 'connected_at', 'updated_at',
            ])
            IntegrationService._refresh_status(integration)
            return integration

        qs = integration.personal_connections.all()
        if user is not None:
            qs = qs.filter(user=user)
        for row in qs:
            if row.connected_account_id:
                try:
                    composio.revoke(row.connected_account_id)
                except composio.ComposioError:
                    pass
        qs.delete()
        IntegrationService._refresh_status(integration)
        return integration

    @staticmethod
    def _refresh_status(integration):
        """CONNECTED if either lane has a live account; else ENABLED."""
        has_personal = integration.personal_connections.exists()
        has_shared = bool(integration.shared_enabled and integration.connected_account_id)
        integration.status = (
            Integration.Status.CONNECTED if (has_personal or has_shared)
            else Integration.Status.ENABLED
        )
        integration.save(update_fields=['status', 'updated_at'])

    @staticmethod
    def enable_personal(integration):
        """Turn on personal connections and ensure personal tool rows exist."""
        if integration.personal_enabled:
            return integration
        integration.personal_enabled = True
        integration.save(update_fields=['personal_enabled', 'updated_at'])
        if not integration.tools.filter(lane=IntegrationTool.Lane.PERSONAL).exists():
            IntegrationService.sync_tools(
                integration, lane=IntegrationTool.Lane.PERSONAL)
        return integration

    @staticmethod
    def disable_personal(integration):
        """Turn off personal connections and drop personal OAuth rows."""
        if not integration.personal_enabled:
            return integration
        IntegrationService.disconnect(integration, lane='personal')
        integration.personal_enabled = False
        integration.save(update_fields=['personal_enabled', 'updated_at'])
        IntegrationService._refresh_status(integration)
        return integration

    @staticmethod
    def enable_shared(integration):
        """Turn on shared and seed its tool policy from personal when present.

        Does not wipe personal connections — options are parallel.
        """
        if integration.shared_enabled:
            return integration
        integration.shared_enabled = True
        integration.mode = Integration.Mode.PERSONAL
        integration.save(update_fields=['shared_enabled', 'mode', 'updated_at'])

        personal = list(integration.tools.filter(lane=IntegrationTool.Lane.PERSONAL))
        if not integration.tools.filter(lane=IntegrationTool.Lane.SHARED).exists():
            if personal:
                IntegrationTool.objects.bulk_create([
                    IntegrationTool(
                        integration=integration, lane=IntegrationTool.Lane.SHARED,
                        slug=t.slug, name=t.name, description=t.description,
                        risk=t.risk, approval=t.approval, is_enabled=t.is_enabled,
                        position=t.position,
                    ) for t in personal
                ])
            else:
                IntegrationService.sync_tools(
                    integration, lane=IntegrationTool.Lane.SHARED)
        return integration

    @staticmethod
    def disable_shared(integration):
        """Turn off shared and drop its org account. Personal untouched."""
        if not integration.shared_enabled:
            return integration
        IntegrationService.disconnect(integration, lane='shared')
        integration.shared_enabled = False
        integration.save(update_fields=['shared_enabled', 'updated_at'])
        IntegrationService._refresh_status(integration)
        return integration

    @staticmethod
    def set_connection_option(integration, option, enable):
        """Turn Personal or Shared on/off. Keep at least one option on."""
        if not enable:
            other_on = (
                integration.shared_enabled if option == 'personal'
                else integration.personal_enabled
            )
            if not other_on:
                return integration
        if option == 'shared':
            return (IntegrationService.enable_shared(integration) if enable
                    else IntegrationService.disable_shared(integration))
        return (IntegrationService.enable_personal(integration) if enable
                else IntegrationService.disable_personal(integration))

    @staticmethod
    def set_mode(integration, mode):
        """Back-compat: 'shared' enables shared; never wipes the other option."""
        if mode == Integration.Mode.SHARED or mode == 'shared':
            return IntegrationService.enable_shared(integration)
        return IntegrationService.enable_personal(integration)

    @staticmethod
    def tools_for_lane(integration, lane='personal'):
        return integration.tools.filter(lane=lane)

    # ── Reading ─────────────────────────────────────────────────────

    @staticmethod
    def for_org(org):
        from django.db.models import Count, Q
        # Progress bar counts personal tools when that option is on.
        personal = Q(tools__lane=IntegrationTool.Lane.PERSONAL, tools__is_enabled=True)
        return (Integration.objects.filter(org=org)
                .annotate(enabled_tools=Count('tools', filter=personal))
                .prefetch_related('teams', 'personal_connections'))

    @staticmethod
    def for_team(team):
        """Apps the org enabled and made available to this team.

        Includes ENABLED (no account yet), CONNECTED, and RECONNECT — team
        admins define policy either way; agents only run when CONNECTED.
        Counts personal-lane tools (the base lane every team sees).
        """
        from django.db.models import Count, Q
        live = (
            Integration.Status.ENABLED,
            Integration.Status.CONNECTED,
            Integration.Status.RECONNECT,
            Integration.Status.PENDING,  # legacy rows until migrated
        )
        personal_on = Q(
            tools__lane=IntegrationTool.Lane.PERSONAL, tools__is_enabled=True)
        return (Integration.objects
                .filter(org=team.org, status__in=live)
                .filter(models_q_available_to(team))
                .annotate(
                    org_enabled_tools=Count('tools', filter=personal_on, distinct=True),
                    team_disabled_tools=Count(
                        'tools',
                        filter=personal_on & Q(
                            tools__team_policies__team=team,
                            tools__team_policies__is_enabled=False,
                        ),
                        distinct=True,
                    ),
                )
                .prefetch_related('tools', 'tools__team_policies', 'personal_connections')
                .distinct())

    @staticmethod
    def board_for_team(team, user):
        """Team Integrations list rows — connection status for this person."""
        rows = []
        for integration in IntegrationService.for_team(team):
            org_on = getattr(integration, 'org_enabled_tools', None)
            disabled = getattr(integration, 'team_disabled_tools', None) or 0
            if org_on is None:
                org_on = integration.tools.filter(
                    lane=IntegrationTool.Lane.PERSONAL, is_enabled=True).count()
                enabled = IntegrationService.team_enabled_count(integration, team)
            else:
                enabled = max(0, org_on - disabled)
            rows.append(TeamAppRow(
                integration=integration,
                enabled_tools=enabled,
                org_enabled_tools=org_on,
                user_connected=IntegrationService.is_connected_for(
                    integration, user, lane=IntegrationTool.Lane.PERSONAL),
                shared_connected=IntegrationService.is_connected_for(
                    integration, user, lane=IntegrationTool.Lane.SHARED),
            ))
        return rows

    @staticmethod
    def get_for_team(team, slug):
        """One available app for the team, or None."""
        if not slug:
            return None
        live = (
            Integration.Status.ENABLED,
            Integration.Status.CONNECTED,
            Integration.Status.RECONNECT,
            Integration.Status.PENDING,
        )
        integration = (Integration.objects
                       .filter(org=team.org, toolkit_slug=slug, status__in=live)
                       .prefetch_related(
                           'tools', 'tools__team_policies', 'teams',
                           'personal_connections')
                       .first())
        if integration is None or not IntegrationService.is_available_to(integration, team):
            return None
        return integration

    @staticmethod
    def team_tool_rows(integration, team, *, show='all', query=''):
        """Sensitive actions for this app, with the team's narrowing.

        Apps-first: the team pane only lists org exceptions (and orphaned
        ones), not the full catalogue spreadsheet.
        """
        policies = list(
            integration.action_policies.order_by('action_name', 'action_slug'))
        tools_by_slug = {
            t.slug: t
            for t in integration.tools.filter(lane=IntegrationTool.Lane.PERSONAL)
        }
        team_policies = {
            p.tool_id: p
            for p in TeamIntegrationTool.objects.filter(
                team=team, tool__integration=integration)
        }
        rows = []
        for policy in policies:
            tool = tools_by_slug.get(policy.action_slug)
            if tool is None:
                # Orphaned or not yet synced on personal lane — synthesise a
                # row so the team can still see / raise the exception.
                tool = IntegrationTool(
                    pk=None, integration=integration,
                    slug=policy.action_slug,
                    name=policy.action_name or policy.action_slug,
                    risk=Risk.WRITE, approval=policy.approval, is_enabled=True,
                )
                team_on, team_approval = True, policy.approval
                grant = Grant(True, policy.approval, 'organization')
            else:
                tip = team_policies.get(tool.pk)
                team_on = True if tip is None else tip.is_enabled
                team_approval = (
                    tip.approval if tip and tip.approval is not None
                    else policy.approval)
                grant = IntegrationService.resolve(tool, team=team)
            rows.append(TeamToolRow(
                tool=tool,
                team_enabled=team_on,
                team_approval=team_approval,
                grant=grant,
            ))
        if show == 'enabled':
            rows = [r for r in rows if r.team_enabled]
        query = (query or '').strip().lower()
        if query:
            rows = [r for r in rows
                    if query in (r.tool.name or '').lower()
                    or query in (r.tool.slug or '').lower()]
        return rows

    @staticmethod
    def catalogue_tool_rows(integration, team=None, *, show='enabled', query=''):
        """Full personal-lane catalogue for pin pickers (operations Limit tools).

        Unlike `team_tool_rows` (org sensitive exceptions only), this returns
        every synced action so an operation can pin any of them.
        """
        tools = list(
            integration.tools.filter(lane=IntegrationTool.Lane.PERSONAL)
            .order_by('name')
        )
        team_policies = {}
        if team is not None:
            team_policies = {
                p.tool_id: p
                for p in TeamIntegrationTool.objects.filter(
                    team=team, tool__integration=integration)
            }
        rows = []
        for tool in tools:
            if not tool.is_enabled:
                continue
            tip = team_policies.get(tool.pk)
            team_on = True if tip is None else tip.is_enabled
            floor = IntegrationService.resolve(tool, team=team)
            team_approval = (
                tip.approval if tip and tip.approval is not None
                else floor.approval)
            rows.append(TeamToolRow(
                tool=tool,
                team_enabled=team_on,
                team_approval=team_approval,
                grant=floor,
            ))
        if show == 'enabled':
            rows = [r for r in rows if r.team_enabled]
        query = (query or '').strip().lower()
        if query:
            rows = [r for r in rows
                    if query in (r.tool.name or '').lower()
                    or query in (r.tool.slug or '').lower()]
        return rows

    @staticmethod
    def action_policies(integration):
        """Org exceptions for the Integrations sensitive-actions UI."""
        return list(
            integration.action_policies.select_related('approver')
            .order_by('orphaned', 'action_name', 'action_slug'))

    @staticmethod
    def policy_for(integration, action_slug):
        return IntegrationActionPolicy.objects.filter(
            integration=integration, action_slug=action_slug,
        ).first()

    @staticmethod
    def add_action_policy(integration, action_slug, *, approval=Approval.TEAM_MEMBER,
                          approver=None, action_name=''):
        """Mark one catalogue action as requiring approval."""
        approval = int(approval)
        if approval <= Approval.NONE:
            raise ValueError('Sensitive actions need an approval level above none')
        slug = (action_slug or '').strip()
        if not slug:
            raise ValueError('action_slug required')
        tool = integration.tools.filter(slug=slug).first()
        name = action_name or (tool.name if tool else '') or slug
        policy, created = IntegrationActionPolicy.objects.update_or_create(
            integration=integration, action_slug=slug,
            defaults={
                'action_name': name,
                'approval': approval,
                'approver': approver,
                'orphaned': tool is None,
            },
        )
        if tool is not None and tool.approval != approval:
            tool.approval = approval
            tool.save(update_fields=['approval'])
        return policy

    @staticmethod
    def remove_action_policy(integration, action_slug):
        IntegrationActionPolicy.objects.filter(
            integration=integration, action_slug=action_slug,
        ).delete()
        IntegrationTool.objects.filter(
            integration=integration, slug=action_slug,
        ).update(approval=Approval.NONE)

    @staticmethod
    def set_action_policy_approval(policy, approval, *, approver=None):
        approval = int(approval)
        if approval <= Approval.NONE:
            IntegrationService.remove_action_policy(
                policy.integration, policy.action_slug)
            return None
        policy.approval = approval
        policy.approver = approver
        policy.save(update_fields=['approval', 'approver', 'updated_at'])
        IntegrationTool.objects.filter(
            integration=policy.integration, slug=policy.action_slug,
        ).update(approval=approval)
        return policy

    @staticmethod
    def set_team_tool(team, tool, *, enabled=None, approval=None):
        if tool.pk is None:
            raise ValueError('Cannot set team policy on an unsaved catalogue row')
        policy, _ = TeamIntegrationTool.objects.get_or_create(team=team, tool=tool)
        if enabled is not None:
            policy.is_enabled = bool(enabled)
        if approval is not None:
            floor = IntegrationService.resolve(tool).approval
            policy.approval = max(int(approval), floor)
        policy.save()
        return policy

    @staticmethod
    def pending_toolkit_slugs(org, team):
        pending = AccessRequest.objects.filter(
            org=org, team=team, status=AccessRequest.Status.PENDING)
        slugs = set(pending.exclude(toolkit_slug='').values_list('toolkit_slug', flat=True))
        slugs |= set(
            pending.filter(integration__isnull=False, tool__isnull=True)
            .values_list('integration__toolkit_slug', flat=True)
        )
        return slugs

    @staticmethod
    def team_enabled_count(integration, team, *, lane=IntegrationTool.Lane.PERSONAL):
        org_on = integration.tools.filter(lane=lane, is_enabled=True)
        disabled = TeamIntegrationTool.objects.filter(
            team=team, tool__in=org_on, is_enabled=False,
        ).count()
        return org_on.count() - disabled

    @staticmethod
    def set_lane_enabled(integration, lane, enabled):
        integration.tools.filter(lane=lane).update(is_enabled=bool(enabled))
        return integration

    @staticmethod
    def is_available_to(integration, team):
        return IntegrationService._available_to(integration, team)

    @staticmethod
    def pending_request(org, *, team=None, integration=None, tool=None, toolkit_slug=''):
        qs = AccessRequest.objects.filter(org=org, status=AccessRequest.Status.PENDING)
        if team is not None:
            qs = qs.filter(team=team)
        if tool is not None:
            return qs.filter(tool=tool).first()
        if integration is not None:
            return qs.filter(integration=integration, tool__isnull=True).first()
        if toolkit_slug:
            return qs.filter(
                toolkit_slug=toolkit_slug, integration__isnull=True, tool__isnull=True,
            ).first()
        return None

    # ── The two rules ───────────────────────────────────────────────

    @staticmethod
    def resolve(tool, *, team=None, operation_approval=None):
        if not tool.is_enabled:
            return Grant(False, tool.approval, 'organization',
                         'Not enabled by the organization')

        # Sparse exception list is the org floor; legacy tool.approval is a
        # mirror kept for older rows / team policies.
        policy = None
        if getattr(tool, 'integration_id', None):
            policy = IntegrationActionPolicy.objects.filter(
                integration_id=tool.integration_id, action_slug=tool.slug,
            ).first()
        org_approval = (
            policy.approval if policy is not None else (tool.approval or Approval.NONE))
        approval, source = org_approval, 'organization'

        if team is not None:
            if not IntegrationService._available_to(tool.integration, team):
                return Grant(False, approval, 'organization',
                             f'{tool.integration.name} is not available to {team.name}')
            tip = next(
                (p for p in tool.team_policies.all() if p.team_id == team.pk), None)
            if tip is not None:
                if not tip.is_enabled:
                    return Grant(False, approval, 'team',
                                 f'Turned off for {team.name}')
                if tip.approval is not None and tip.approval > approval:
                    approval, source = tip.approval, 'team'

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
        """Compat: raising approval creates/updates a sparse exception."""
        approval = int(approval)
        if approval > Approval.NONE:
            IntegrationService.add_action_policy(
                tool.integration, tool.slug,
                approval=approval, action_name=tool.name,
            )
        else:
            IntegrationService.remove_action_policy(tool.integration, tool.slug)
        tool.approval = approval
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
        if not approved:
            return request

        if request.tool_id:
            IntegrationService.set_tool_enabled(request.tool, True)
            if request.team_id:
                IntegrationService.set_team_tool(
                    request.team, request.tool, enabled=True)
            return request

        if request.team_id and request.integration_id:
            integration = request.integration
            if integration.availability == Integration.Availability.ALL:
                return request
            teams = list(integration.teams.all())
            if request.team not in teams:
                teams.append(request.team)
            IntegrationService.set_availability(
                integration, Integration.Availability.SELECTED, teams)
        return request

    @staticmethod
    def personal_status(integration, org_member_count):
        connected = integration.personal_connections.count()
        return {'connected': connected, 'total': org_member_count}

    @staticmethod
    def is_connected_for(integration, user, *, lane='personal'):
        """Whether this user (or the org, for shared) has credentials on a lane."""
        if lane == 'shared':
            return bool(integration.shared_enabled and integration.connected_account_id)
        if user is None:
            return False
        return PersonalConnection.objects.filter(
            integration=integration, user=user).exists()

    @staticmethod
    def usable_for(integration, user):
        """True if the user can run tools — own personal account or org shared."""
        if IntegrationService.is_connected_for(integration, user, lane='personal'):
            return True
        return IntegrationService.is_connected_for(integration, user, lane='shared')


def models_q_available_to(team):
    from django.db.models import Q
    return Q(availability=Integration.Availability.ALL) | Q(teams=team)
