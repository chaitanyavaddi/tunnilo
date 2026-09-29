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
        IntegrationService.set_tool_approval(self.tool, Approval.TEAM_MEMBER)
        IntegrationService.set_team_tool(self.content, self.tool, approval=Approval.TEAM_MEMBER)
        # ...then the org tightens. The team's old choice must not win.
        IntegrationService.set_tool_approval(self.tool, Approval.ORG_ADMIN)
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.ORG_ADMIN)
        self.assertEqual(grant.source, 'organization')


class SparseActionPolicyTests(ResolveFixture):
    """Apps-first: open by default; only listed exceptions raise approval."""

    def test_new_tool_defaults_to_no_approval(self):
        open_tool = IntegrationTool.objects.create(
            integration=self.integration, slug='GMAIL_FETCH_EMAILS',
            name='Fetch emails', risk=Risk.READ, is_enabled=True)
        grant = IntegrationService.resolve(open_tool, team=self.content)
        self.assertEqual(grant.approval, Approval.NONE)

    def test_exception_raises_org_floor(self):
        IntegrationService.add_action_policy(
            self.integration, 'GMAIL_SEND_EMAIL',
            approval=Approval.ORG_ADMIN, action_name='Send an email')
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.ORG_ADMIN)
        self.assertEqual(grant.source, 'organization')

    def test_removing_exception_opens_the_action(self):
        IntegrationService.add_action_policy(
            self.integration, 'GMAIL_SEND_EMAIL', approval=Approval.TEAM_ADMIN)
        IntegrationService.remove_action_policy(
            self.integration, 'GMAIL_SEND_EMAIL')
        grant = IntegrationService.resolve(self.reload(), team=self.content)
        self.assertEqual(grant.approval, Approval.NONE)

    def test_set_tool_approval_compat_writes_exception(self):
        IntegrationService.set_tool_approval(self.tool, Approval.ORG_ADMIN)
        from tools.models import IntegrationActionPolicy
        self.assertTrue(
            IntegrationActionPolicy.objects.filter(
                integration=self.integration, action_slug='GMAIL_SEND_EMAIL',
                approval=Approval.ORG_ADMIN,
            ).exists())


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
            approval=Approval.TEAM_MEMBER, is_enabled=True)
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


class AccessRequestTests(ResolveFixture):
    """Approving a team's ask for an app puts them on its availability list."""

    def test_approving_an_app_ask_adds_the_team(self):
        IntegrationService.set_availability(
            self.integration, Integration.Availability.SELECTED, [self.sales])
        req = IntegrationService.request_access(
            self.org, self.user, team=self.content, integration=self.integration,
            toolkit_slug='gmail', note='Content needs Gmail')
        IntegrationService.decide_request(req, True, self.user)
        self.integration.refresh_from_db()
        self.assertEqual(self.integration.availability, Integration.Availability.SELECTED)
        self.assertIn(self.content, list(self.integration.teams.all()))
        self.assertIn(self.sales, list(self.integration.teams.all()))

    def test_approving_a_tool_ask_turns_it_on_for_the_team(self):
        IntegrationService.set_tool_enabled(self.tool, False)
        req = IntegrationService.request_access(
            self.org, self.user, team=self.content, integration=self.integration,
            tool=self.tool, toolkit_slug='gmail')
        IntegrationService.decide_request(req, True, self.user)
        self.tool.refresh_from_db()
        self.assertTrue(self.tool.is_enabled)
        self.assertTrue(IntegrationService.resolve(self.reload(), team=self.content).allowed)


class DualLaneTests(ResolveFixture):
    """Personal and shared are parallel options; enabling one never wipes the other."""

    def test_enable_shared_keeps_personal_connections(self):
        from tools.models import PersonalConnection
        PersonalConnection.objects.create(
            integration=self.integration, user=self.user,
            connected_account_id='ca_personal')
        IntegrationService.enable_shared(self.integration)
        self.integration.refresh_from_db()
        self.assertTrue(self.integration.shared_enabled)
        self.assertTrue(
            PersonalConnection.objects.filter(
                integration=self.integration, user=self.user).exists())

    def test_set_mode_shared_does_not_wipe_personal(self):
        from tools.models import PersonalConnection
        PersonalConnection.objects.create(
            integration=self.integration, user=self.user,
            connected_account_id='ca_personal')
        IntegrationService.set_mode(self.integration, Integration.Mode.SHARED)
        self.assertTrue(
            PersonalConnection.objects.filter(
                integration=self.integration, user=self.user).exists())
        self.assertTrue(self.integration.shared_enabled)

    def test_enable_shared_seeds_a_separate_tool_lane(self):
        IntegrationService.enable_shared(self.integration)
        shared = self.integration.tools.filter(lane=IntegrationTool.Lane.SHARED)
        self.assertTrue(shared.filter(slug='GMAIL_SEND_EMAIL').exists())
        personal = self.integration.tools.filter(lane=IntegrationTool.Lane.PERSONAL)
        self.assertEqual(personal.count(), 1)

    def test_connection_summary_lists_both_when_shared_on(self):
        self.assertEqual(self.integration.connection_summary, 'Personal')
        IntegrationService.enable_shared(self.integration)
        self.integration.refresh_from_db()
        self.assertEqual(self.integration.connection_summary, 'Personal · Shared')

    def test_account_prefers_personal_then_shared(self):
        from engine.crewai_tools.composio_provider import _account_for
        from tools.models import PersonalConnection

        self.integration.shared_enabled = True
        self.integration.connected_account_id = 'ca_shared'
        self.integration.save()
        account, lane = _account_for(self.integration, self.user)
        self.assertEqual(account, 'ca_shared')
        self.assertEqual(lane, IntegrationTool.Lane.SHARED)

        PersonalConnection.objects.create(
            integration=self.integration, user=self.user,
            connected_account_id='ca_personal')
        # Refresh prefetch cache
        integration = (Integration.objects
                       .prefetch_related('personal_connections')
                       .get(pk=self.integration.pk))
        account, lane = _account_for(integration, self.user)
        self.assertEqual(account, 'ca_personal')
        self.assertEqual(lane, IntegrationTool.Lane.PERSONAL)

    def test_cannot_disable_last_connection_option(self):
        self.assertTrue(self.integration.personal_enabled)
        self.assertFalse(self.integration.shared_enabled)
        IntegrationService.set_connection_option(
            self.integration, 'personal', False)
        self.integration.refresh_from_db()
        self.assertTrue(self.integration.personal_enabled)

    def test_can_switch_to_shared_only(self):
        IntegrationService.enable_shared(self.integration)
        IntegrationService.set_connection_option(
            self.integration, 'personal', False)
        self.integration.refresh_from_db()
        self.assertFalse(self.integration.personal_enabled)
        self.assertTrue(self.integration.shared_enabled)
