"""Draft + submit tool access / enable requests for chat.

Generic over tool identity (`tool_slug`). Integration-backed (Composio) actions
are one resolution path today; the draft shape and chat card stay provider-
agnostic so other tool kinds can plug in later.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from integrations.service import IntegrationService
from tools.models import AccessRequest, Approval, Integration, IntegrationTool


@dataclass
class AccessDraft:
    """What the agent should show the human, and whether they can send a request.

    `tool_slug` is the stable id (e.g. SLACK_UPDATES_A_SLACK_MESSAGE).
    `action_slug` is kept as an alias in JSON for older cards / posts.
    """
    tool_slug: str
    reason: str
    approver: str  # 'team admin' | 'org admin' | 'agent editor'
    can_request: bool
    message: str
    # What the human should do next (card + agent speech).
    next_step: str = ''
    # Short line the agent should tell the user (never invent a workaround).
    speak: str = ''
    tool_name: str = ''
    toolkit_slug: str = ''
    integration_id: int | None = None
    tool_id: int | None = None
    team_id: int | None = None
    org_id: int | None = None
    agent_id: int | None = None
    operation_name: str = ''
    operation_public_id: str = ''
    # True when this user may open the operation editor and flip the tool on.
    can_enable: bool = False
    # Back-compat key written into JSON.
    action_slug: str = ''

    def __post_init__(self):
        if not self.action_slug:
            self.action_slug = self.tool_slug
        if not self.tool_slug:
            self.tool_slug = self.action_slug
        if not self.speak:
            self.speak = self.message
        if not self.next_step:
            self.next_step = self.message

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, raw: str) -> 'AccessDraft':
        data = json.loads(raw)
        # Older drafts only had action_slug.
        if not data.get('tool_slug') and data.get('action_slug'):
            data['tool_slug'] = data['action_slug']
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})

    @property
    def operation_tools_path(self) -> str:
        """Relative path to the operation Tools tab (empty when unknown)."""
        if not self.operation_public_id:
            return ''
        return f'/agents/ops/{self.operation_public_id}/?tab=tools'


def draft_access_request(*, org_id, team_id, agent_id, user_id,
                         tool_slug='', action_slug='', reason='') -> AccessDraft:
    """Decide who must act and what the human should do next.

    Accepts `tool_slug` (preferred) or legacy `action_slug`.
    """
    slug = (tool_slug or action_slug or '').strip()
    reason = (reason or '').strip() or f'Need {slug} for this task.'

    if not slug:
        return AccessDraft(
            tool_slug='', reason=reason, approver='org admin',
            can_request=False,
            message='No tool was named.',
            speak='I need a specific tool name before I can ask for access.',
            next_step='Name the missing tool and try again.',
            org_id=org_id, team_id=team_id, agent_id=agent_id,
        )

    from agents.models import Agent, Operation, OperationTool
    from tools.models import Tool

    agent = Agent.objects.filter(pk=agent_id).select_related('team', 'org').first()
    team = agent.team if agent else None
    if team_id and team is None:
        from teams.models import Team
        team = Team.objects.filter(pk=team_id).first()

    op_hint = _best_operation(agent_id, slug)

    # Already on an enabled operation for this agent → nothing to request.
    # null action_slugs = whole app (search); a list = explicit pins.
    # Use __isnull (not `= None`) — Django JSONField exact-None emits a
    # deprecation warning whose kwargs crash under CrewAI's warnings filter.
    whole_app = OperationTool.objects.filter(
        operation__agent_id=agent_id, operation__is_enabled=True,
        tool__kind=Tool.Kind.COMPOSIO, is_enabled=True,
        action_slugs__isnull=True,
    ).select_related('operation', 'tool')
    for link in whole_app:
        toolkit = (link.tool.config or {}).get('toolkit_slug') or ''
        if not toolkit and link.tool.slug.startswith('composio-'):
            toolkit = link.tool.slug[len('composio-'):]
        if toolkit and slug.upper().startswith(toolkit.upper() + '_'):
            tool = (IntegrationTool.objects
                    .filter(integration__org_id=org_id, slug=slug, is_enabled=True)
                    .select_related('integration').first())
            if tool is not None:
                grant = IntegrationService.resolve(tool, team=team)
                if grant.allowed and grant.approval > Approval.NONE:
                    return _sensitive_draft(
                        slug=slug, reason=reason, tool=tool, grant=grant,
                        org_id=org_id, team_id=getattr(team, 'pk', None),
                        agent_id=agent_id, op_hint=op_hint,
                    )
            return AccessDraft(
                tool_slug=slug, reason=reason, approver='agent editor',
                can_request=False,
                message=f'`{slug}` is already available via {toolkit} on this agent.',
                speak=f'`{slug}` is already available — I should use it directly.',
                next_step='No action needed; retry the original request.',
                tool_name=_tool_label(slug),
                org_id=org_id, team_id=getattr(team, 'pk', None),
                agent_id=agent_id,
                operation_name=link.operation.name if link.operation_id else '',
                operation_public_id=str(link.operation.public_id) if link.operation_id else '',
            )

    on_operation = OperationTool.objects.filter(
        operation__agent_id=agent_id, operation__is_enabled=True,
        tool__kind=Tool.Kind.COMPOSIO, is_enabled=True,
        action_slugs__isnull=False,
    ).select_related('operation', 'tool')
    pinned_without_slug = None
    for link in on_operation:
        if slug in (link.action_slugs or []):
            tool = (IntegrationTool.objects
                    .filter(integration__org_id=org_id, slug=slug, is_enabled=True)
                    .select_related('integration').first())
            if tool is not None:
                grant = IntegrationService.resolve(tool, team=team)
                if grant.allowed and grant.approval > Approval.NONE:
                    return _sensitive_draft(
                        slug=slug, reason=reason, tool=tool, grant=grant,
                        org_id=org_id, team_id=getattr(team, 'pk', None),
                        agent_id=agent_id, op_hint=op_hint,
                    )
            return AccessDraft(
                tool_slug=slug, reason=reason, approver='agent editor',
                can_request=False,
                message=f'`{slug}` is already enabled on this agent.',
                speak=f'`{slug}` is already available — I should use it directly.',
                next_step='No action needed; retry the original request.',
                tool_name=_tool_label(slug),
                org_id=org_id, team_id=getattr(team, 'pk', None),
                agent_id=agent_id,
                operation_name=link.operation.name if link.operation_id else '',
                operation_public_id=str(link.operation.public_id) if link.operation_id else '',
            )
        toolkit = (link.tool.config or {}).get('toolkit_slug') or ''
        if not toolkit and link.tool.slug.startswith('composio-'):
            toolkit = link.tool.slug[len('composio-'):]
        if toolkit and slug.upper().startswith(toolkit.upper() + '_'):
            pinned_without_slug = (link, toolkit)

    tool = (IntegrationTool.objects
            .filter(integration__org_id=org_id, slug=slug, is_enabled=True)
            .select_related('integration').first())
    if tool is None:
        toolkit = slug.split('_')[0].lower() if '_' in slug else ''
        integration = Integration.objects.filter(
            org_id=org_id, toolkit_slug=toolkit).first() if toolkit else None
        label = _tool_label(slug)
        return AccessDraft(
            tool_slug=slug, reason=reason, approver='org admin',
            can_request=True,
            message=(
                f'`{label}` is not available for this organization yet. '
                f'Send a request so an org admin can enable it.'
            ),
            speak=(
                f'I do not have `{label}` yet. Please send the permission '
                f'request below so an org admin can enable it.'
            ),
            next_step='Click Send request — an org admin reviews Approvals.',
            tool_name=label,
            toolkit_slug=toolkit or (integration.toolkit_slug if integration else ''),
            integration_id=integration.pk if integration else None,
            org_id=org_id, team_id=getattr(team, 'pk', None),
            agent_id=agent_id,
            **op_hint,
        )

    label = tool.name or _tool_label(slug)
    grant = IntegrationService.resolve(tool, team=team)
    if grant.allowed and grant.approval > Approval.NONE:
        # On the app but sensitive — still need a human yes (even before
        # operation attach messaging).
        return _sensitive_draft(
            slug=slug, reason=reason, tool=tool, grant=grant,
            org_id=org_id, team_id=getattr(team, 'pk', None),
            agent_id=agent_id, op_hint=op_hint,
        )
    if grant.allowed:
        op_name = op_hint.get('operation_name') or 'this operation'
        can_enable = _user_can_configure_agent(user_id, agent)
        app = tool.integration.toolkit_slug or tool.integration.name
        if pinned_without_slug is not None:
            link, toolkit = pinned_without_slug
            op_name = link.operation.name if link.operation_id else op_name
            public_id = (str(link.operation.public_id)
                         if can_enable and link.operation_id else '')
            if can_enable:
                speak = (
                    f'`{label}` is outside the pinned {toolkit} tools on '
                    f'{op_name}. Open Tools and choose Use entire app '
                    f'(or pin `{label}`), then ask me again.'
                )
                next_step = (
                    f'Open {op_name} → Tools → Use entire app for {toolkit}, '
                    f'then retry.'
                )
            else:
                speak = (
                    f'`{label}` is outside the pinned {toolkit} tools on '
                    f'{op_name}. Ask the agent owner to open Tools and choose '
                    f'Use entire app (or pin `{label}`), then try again.'
                )
                next_step = (
                    f'Ask an agent owner to Use entire app for {toolkit} '
                    f'on {op_name}.'
                )
                public_id = ''
            return AccessDraft(
                tool_slug=slug, reason=reason, approver='agent editor',
                can_request=False,
                can_enable=can_enable,
                message=(
                    f'`{label}` is allowed for this team, but {op_name} only '
                    f'has pinned {toolkit} actions.'
                ),
                speak=speak,
                next_step=next_step,
                tool_name=label,
                toolkit_slug=tool.integration.toolkit_slug,
                integration_id=tool.integration_id, tool_id=tool.pk,
                org_id=org_id, team_id=getattr(team, 'pk', None),
                agent_id=agent_id,
                operation_name=op_name,
                operation_public_id=public_id,
            )

        if can_enable:
            speak = (
                f'I can\'t do that yet because {app} is not on {op_name}. '
                f'Open that operation\'s Tools tab and choose Use entire app '
                f'for {app}, then ask me again.'
            )
            next_step = (
                f'Open {op_name} → Tools → Use entire app for {app}, then retry.'
            )
            public_id = op_hint.get('operation_public_id', '')
        else:
            speak = (
                f'I can\'t do that yet because {app} is not on {op_name}. '
                f'Ask the agent owner, a team admin, or an org admin to attach '
                f'{app} under Tools (Use entire app), then try again.'
            )
            next_step = (
                f'Ask an agent owner / team admin / org admin to attach '
                f'{app} on {op_name}.'
            )
            public_id = ''
        return AccessDraft(
            tool_slug=slug, reason=reason, approver='agent editor',
            can_request=False,
            can_enable=can_enable,
            message=(
                f'`{label}` is allowed for this team but {app} is not attached '
                f'to {op_name}.'
            ),
            speak=speak,
            next_step=next_step,
            tool_name=label,
            toolkit_slug=tool.integration.toolkit_slug,
            integration_id=tool.integration_id, tool_id=tool.pk,
            org_id=org_id, team_id=getattr(team, 'pk', None),
            agent_id=agent_id,
            operation_name=op_hint.get('operation_name', ''),
            operation_public_id=public_id,
        )

    return AccessDraft(
        tool_slug=slug, reason=reason, approver='team admin',
        can_request=True,
        message=(
            f'`{label}` is blocked by team or org policy. Send a request '
            f'so a team admin can allow it.'
        ),
        speak=(
            f'I can\'t use `{label}` yet — it is blocked by policy. '
            f'Please send the permission request below for a team admin.'
        ),
        next_step='Click Send request — a team admin reviews Approvals.',
        tool_name=label,
        toolkit_slug=tool.integration.toolkit_slug,
        integration_id=tool.integration_id, tool_id=tool.pk,
        org_id=org_id, team_id=getattr(team, 'pk', None),
        agent_id=agent_id,
        **op_hint,
    )


def submit_access_request(*, user, draft: AccessDraft) -> AccessRequest | None:
    """Persist the AccessRequest after the human confirms the draft card."""
    slug = draft.tool_slug or draft.action_slug
    if not draft.can_request or not slug:
        return None
    if AccessRequest.objects.filter(
        org_id=draft.org_id, requested_by=user,
        toolkit_slug=draft.toolkit_slug or '',
        tool_id=draft.tool_id,
        status=AccessRequest.Status.PENDING,
        note__contains=slug,
    ).exists():
        return AccessRequest.objects.filter(
            org_id=draft.org_id, requested_by=user,
            status=AccessRequest.Status.PENDING,
            note__contains=slug,
        ).first()

    from orgs.models import Organization
    from teams.models import Team

    org = Organization.objects.filter(pk=draft.org_id).first()
    if org is None:
        return None
    team = Team.objects.filter(pk=draft.team_id).first() if draft.team_id else None
    integration = (Integration.objects.filter(pk=draft.integration_id).first()
                   if draft.integration_id else None)
    tool = (IntegrationTool.objects.filter(pk=draft.tool_id).first()
            if draft.tool_id else None)
    note = f'{slug}: {draft.reason}'[:500]
    return IntegrationService.request_access(
        org=org, user=user, team=team, integration=integration, tool=tool,
        toolkit_slug=draft.toolkit_slug or '', note=note,
    )


def _tool_label(slug: str) -> str:
    return (slug or '').replace('_', ' ').strip() or slug


def _approval_approver_label(level: int) -> str:
    if level >= Approval.ORG_ADMIN:
        return 'org admin'
    if level >= Approval.TEAM_ADMIN:
        return 'team admin'
    return 'team member'


def _sensitive_draft(*, slug, reason, tool, grant, org_id, team_id, agent_id,
                     op_hint) -> AccessDraft:
    """Action is allowed but marked sensitive — human must approve first."""
    label = tool.name or _tool_label(slug)
    approver = _approval_approver_label(grant.approval)
    return AccessDraft(
        tool_slug=slug, reason=reason, approver=approver,
        can_request=True,
        message=(
            f'`{label}` is marked sensitive and needs {approver} approval '
            f'before use.'
        ),
        speak=(
            f'I can\'t run `{label}` yet — it needs {approver} approval. '
            f'Please send the request below.'
        ),
        next_step=f'Click Send request — a {approver} reviews Approvals.',
        tool_name=label,
        toolkit_slug=tool.integration.toolkit_slug,
        integration_id=tool.integration_id, tool_id=tool.pk,
        org_id=org_id, team_id=team_id, agent_id=agent_id,
        **op_hint,
    )


def _user_can_configure_agent(user_id, agent) -> bool:
    """Owner, team admin, or org admin may enable tools on an operation.

    Ordinary members only get a "ask someone who can" message — not an
    Open-tools deep link.
    """
    if not user_id or agent is None:
        return False
    from django.contrib.auth import get_user_model
    from orgs.rules import is_org_admin
    from teams.rules import is_team_admin

    user = get_user_model().objects.filter(pk=user_id).first()
    if user is None:
        return False
    if user.is_superuser:
        return True
    if agent.owner_id == user.pk or agent.created_by_id == user.pk:
        return True
    if is_team_admin(user, agent.team):
        return True
    if is_org_admin(user, agent.org):
        return True
    return False


def _best_operation(agent_id, tool_slug: str) -> dict:
    """Pick an operation the human should open to enable this tool.

    Prefer an enabled operation that already has the toolkit attached;
    otherwise the agent's first enabled operation.
    """
    from agents.models import Operation, OperationTool
    from tools.models import Tool

    empty = {'operation_name': '', 'operation_public_id': ''}
    if not agent_id:
        return empty

    toolkit = tool_slug.split('_')[0].lower() if '_' in tool_slug else ''
    ops = list(Operation.objects.filter(
        agent_id=agent_id, is_enabled=True).order_by('order', 'id'))
    if not ops:
        ops = list(Operation.objects.filter(agent_id=agent_id).order_by('order', 'id')[:1])
    if not ops:
        return empty

    if toolkit:
        stub_ids = set(Tool.objects.filter(
            org_id=ops[0].org_id, kind=Tool.Kind.COMPOSIO,
            slug=f'composio-{toolkit}',
        ).values_list('pk', flat=True))
        if stub_ids:
            hit = (OperationTool.objects
                   .filter(operation__in=ops, tool_id__in=stub_ids)
                   .select_related('operation')
                   .first())
            if hit:
                return {
                    'operation_name': hit.operation.name,
                    'operation_public_id': str(hit.operation.public_id),
                }

    op = ops[0]
    return {
        'operation_name': op.name,
        'operation_public_id': str(op.public_id),
    }
