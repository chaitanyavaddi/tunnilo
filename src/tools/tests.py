"""Access is the intersection, approval is the maximum.

Everything the Integrations screens promise rests on those two sentences, so
they are tested directly rather than through a view.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase

User = get_user_model()

from orgs.models import OrgMember, Organization
from teams.models import Team
from tools.composio_api import risk_for
from tools.integrations import IntegrationService
from tools.models import Approval, Integration, IntegrationTool, Risk


class RiskDerivationTests(TestCase):
    """The catalogue classifies itself off Composio's MCP annotation tags."""

    def test_read_only_is_read(self):
        self.assertEqual(
            risk_for('GMAIL_FETCH_EMAILS', ['important', 'readOnlyHint', 'openWorldHint']),
            'read')

    def test_destructive_outranks_read(self):
        self.assertEqual(
            risk_for('GMAIL_DELETE_DRAFT', ['destructiveHint', 'readOnlyHint']),
            'irreversible')

    def test_sending_is_external(self):
        self.assertEqual(risk_for('GMAIL_SEND_EMAIL', ['important']), 'external')

    def test_email_as_a_noun_is_not_external(self):
        # The trap: 'EMAIL' appears in both of these and neither sends anything.
        self.assertEqual(risk_for('GMAIL_CREATE_EMAIL_DRAFT', ['important']), 'write')
        self.assertEqual(risk_for('GMAIL_ADD_LABEL_TO_EMAIL', ['idempotentHint']), 'write')

    def test_open_world_alone_carries_no_signal(self):
        self.assertEqual(risk_for('NOTION_CREATE_PAGE', ['openWorldHint']), 'write')


class ResolveFixture(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Northwind', subdomain='northwind')
        self.user = User.objects.create_user(email='dana@nw.test', password='x', name='Dana')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.content = Team.objects.create(org=self.org, name='Content Team', slug='content')
        self.sales = Team.objects.create(org=self.org, name='Sales', slug='sales')

        self.integration = Integration.objects.create(
            org=self.org, toolkit_slug='gmail', name='Gmail',
            status=Integration.Status.CONNECTED)
        self.tool = IntegrationTool.objects.create(
            integration=self.integration, slug='GMAIL_SEND_EMAIL', name='Send an email',
            risk=Risk.EXTERNAL, approval=Approval.TEAM_ADMIN, is_enabled=True)

    def reload(self):
        return (IntegrationTool.objects
                .prefetch_related('team_policies', 'integration__teams')
                .get(pk=self.tool.pk))


class AccessIsTheIntersectionTests(ResolveFixture):

    def test_org_disabled_blocks_everyone(self):
        IntegrationService.set_tool_enabled(self.tool, False)
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertFalse(grant.allowed)
        self.assertEqual(grant.source, 'organization')

    def test_team_not_on_the_list_is_blocked(self):
        IntegrationService.set_availability(
            self.integration, Integration.Availability.SELECTED, [self.content])
        self.assertTrue(IntegrationService.resolve(self.reload(), team=self.content).allowed)
        blocked = IntegrationService.resolve(self.reload(), team=self.sales)
        self.assertFalse(blocked.allowed)
        self.assertIn('Sales', blocked.reason)

    def test_team_can_turn_a_tool_off_for_itself_only(self):
        IntegrationService.set_team_tool(self.content, self.tool, enabled=False)
        self.assertFalse(IntegrationService.resolve(self.reload(), team=self.content).allowed)
        self.assertTrue(IntegrationService.resolve(self.reload(), team=self.sales).allowed)


class ApprovalIsTheMaximumTests(ResolveFixture):

    def test_no_team_policy_inherits_the_org(self):
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.TEAM_ADMIN)
        self.assertEqual(grant.source, 'organization')

    def test_a_team_may_go_stricter(self):
        IntegrationService.set_team_tool(self.content, self.tool, approval=Approval.ORG_ADMIN)
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.ORG_ADMIN)
        self.assertEqual(grant.source, 'team')

    def test_a_team_may_not_go_looser(self):
        IntegrationService.set_team_tool(self.content, self.tool, approval=Approval.NONE)
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.TEAM_ADMIN)

    def test_an_operation_may_go_stricter(self):
        grant = IntegrationService.resolve(
            self.reload(), team=self.content, operation_approval=Approval.ORG_ADMIN)
        self.assertEqual(grant.approval, Approval.ORG_ADMIN)
        self.assertEqual(grant.source, 'operation')

    def test_an_operation_may_not_go_looser(self):
        grant = IntegrationService.resolve(
            self.reload(), team=self.content, operation_approval=Approval.NONE)
        self.assertEqual(grant.approval, Approval.TEAM_ADMIN)
        self.assertEqual(grant.source, 'organization')

    def test_raising_the_org_level_clamps_a_team_that_had_gone_lower(self):
        # The team settles on 'agent owner' while the org allows it...
        IntegrationService.set_tool_approval(self.tool, Approval.AGENT_OWNER)
        IntegrationService.set_team_tool(self.content, self.tool, approval=Approval.AGENT_OWNER)
        # ...then the org tightens. The team's old choice must not win.
        IntegrationService.set_tool_approval(self.tool, Approval.ORG_ADMIN)
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.ORG_ADMIN)
        self.assertEqual(grant.source, 'organization')


class ComposioHandoffTests(ResolveFixture):
    """What the CrewAI provider is actually handed.

    The slug list is the security boundary: Composio is asked for exactly
    these and nothing else, so an action missing here is one the agent cannot
    reach even by asking for it by name.
    """

    def setUp(self):
        super().setUp()
        from agents.models import Agent
        self.draft = IntegrationTool.objects.create(
            integration=self.integration, slug='GMAIL_CREATE_EMAIL_DRAFT',
            name='Create a draft', risk=Risk.WRITE,
            approval=Approval.AGENT_OWNER, is_enabled=True)
        self.off = IntegrationTool.objects.create(
            integration=self.integration, slug='GMAIL_MOVE_TO_TRASH',
            name='Move to trash', risk=Risk.IRREVERSIBLE,
            approval=Approval.ORG_ADMIN, is_enabled=False)
        self.agent = Agent.objects.create(
            org=self.org, team=self.content, owner=self.user, name='Writer',
            slug='writer', role='Writer', goal='Write')

    def slugs(self):
        from engine.crewai_tools.composio_provider import _allowed_slugs
        from tools.models import Integration
        fresh = (Integration.objects
                 .prefetch_related('tools__team_policies', 'teams')
                 .get(pk=self.integration.pk))
        return sorted(_allowed_slugs(fresh, self.agent))

    def test_only_org_enabled_tools_are_offered(self):
        self.assertEqual(self.slugs(), ['GMAIL_CREATE_EMAIL_DRAFT', 'GMAIL_SEND_EMAIL'])

    def test_a_team_veto_removes_it_from_the_handoff(self):
        IntegrationService.set_team_tool(self.content, self.tool, enabled=False)
        self.assertEqual(self.slugs(), ['GMAIL_CREATE_EMAIL_DRAFT'])

    def test_an_app_not_available_to_the_team_offers_nothing(self):
        IntegrationService.set_availability(
            self.integration, Integration.Availability.SELECTED, [self.sales])
        self.assertEqual(self.slugs(), [])

    def test_toolkit_is_read_from_the_row_config_then_the_slug(self):
        from engine.crewai_tools.composio_provider import _toolkits_for
        from tools.models import Tool

        configured = Tool(slug='composio-gmail', kind=Tool.Kind.COMPOSIO,
                          config={'toolkit_slug': 'gmail'})
        bare = Tool(slug='composio-slack', kind=Tool.Kind.COMPOSIO, config={})
        self.assertEqual(_toolkits_for([configured, bare]), {'gmail', 'slack'})

    def test_the_cap_is_shared_out_rather_than_taken_by_the_first_app(self):
        from engine.crewai_tools.composio_provider import _trim

        trimmed = _trim({'github': [f'G{i}' for i in range(30)],
                         'gmail': [f'M{i}' for i in range(5)]}, 10)
        # GitHub's 874 actions must not crowd Gmail out entirely.
        self.assertEqual(len(trimmed['github']), 5)
        self.assertEqual(len(trimmed['gmail']), 5)
