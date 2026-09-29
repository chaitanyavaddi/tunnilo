"""Composio runtime note + access-request drafts — no live Composio calls."""
from django.contrib.auth import get_user_model
from django.test import TestCase

from agents.access_requests import draft_access_request, submit_access_request
from agents.composio_guidance import (
    GUIDANCE_END, GUIDANCE_START, INSTRUCTIONS_END, INSTRUCTIONS_START,
    SEARCH_TOOL, append_to_body, refresh, render_block, strip_from_skill,
)
from agents.models import Agent, Operation, OperationTool
from engine.adapters.crewai_adapter import operation_to_markdown
from orgs.models import Organization, OrgMember
from skills.models import Skill
from teams.models import Team, TeamMember
from tools.models import AccessRequest, Integration, IntegrationTool, Tool


class GuidanceBlockTests(TestCase):
    def test_render_block_teaches_search_and_allowlist(self):
        block = render_block(
            enabled_slugs={'SLACK_SEND_MESSAGE'},
            toolkits=['slack'],
        )
        self.assertIn(GUIDANCE_START, block)
        self.assertIn(GUIDANCE_END, block)
        self.assertNotIn('## Tool guidance', block)
        # Vendor name stays out of prose; the search tool slug is the exception
        # (that is the literal name on the tool list).
        self.assertNotIn('Composio', block.replace(SEARCH_TOOL, ''))
        self.assertIn(SEARCH_TOOL, block)
        self.assertIn('Request tool access', block)
        self.assertIn('provider internals', block)
        self.assertIn('missing tool or app', block)
        self.assertNotIn('channel ID', block)
        self.assertNotIn('Slack', block)
        self.assertIn('`SLACK_SEND_MESSAGE`', block)
        self.assertIn('`slack`', block)
        self.assertIn('Pinned actions', block)

    def test_render_block_whole_apps(self):
        block = render_block(
            toolkits=['slack'],
            whole_apps=['slack'],
        )
        self.assertIn('available in full', block)
        self.assertIn('`slack`', block)
        self.assertIn(SEARCH_TOOL, block)
        self.assertNotIn('Pinned actions', block)

    def test_strip_removes_baked_note_from_editor_skill(self):
        org = Organization.objects.create(name='Acme', subdomain='acme-g')
        team = Team.objects.create(org=org, name='Eng', slug='eng')
        agent = Agent.objects.create(org=org, team=team, name='Bot', slug='bot')
        body = (
            '## Role\nHelp with Slack.\n\n'
            f'{GUIDANCE_START}\nold playbook\n{GUIDANCE_END}\n'
        )
        skill = Skill.objects.create(
            org=org, name='op', slug='op',
            markdown_body=body, body_html='<p>Help</p><p>old playbook</p>')
        op = Operation.objects.create(
            org=org, agent=agent, name='Slack help', slug='slack-help', skill=skill)
        Tool.objects.create(
            org=org, name='Slack', slug='composio-slack',
            kind=Tool.Kind.COMPOSIO, config={'toolkit_slug': 'slack'})
        OperationTool.objects.create(
            operation=op, tool=Tool.objects.get(slug='composio-slack'),
            action_slugs=['SLACK_SEND_MESSAGE'])

        self.assertTrue(strip_from_skill(op))
        skill.refresh_from_db()
        self.assertIn('## Role', skill.markdown_body)
        self.assertIn('Help with Slack', skill.markdown_body)
        self.assertNotIn(GUIDANCE_START, skill.markdown_body)
        self.assertNotIn('old playbook', skill.markdown_body)
        # refresh is an alias for strip — no re-bake into the editor.
        self.assertFalse(refresh(op))

    def test_append_to_body_adds_note_only_for_prompt(self):
        org = Organization.objects.create(name='Acme', subdomain='acme-a2')
        team = Team.objects.create(org=org, name='Eng', slug='eng')
        agent = Agent.objects.create(org=org, team=team, name='Bot', slug='bot')
        skill = Skill.objects.create(
            org=org, name='op', slug='op-a2',
            markdown_body='Help the user.\n', body_html='<p>Help</p>')
        op = Operation.objects.create(
            org=org, agent=agent, name='Help', slug='help', skill=skill)
        Tool.objects.create(
            org=org, name='Slack', slug='composio-slack',
            kind=Tool.Kind.COMPOSIO, config={'toolkit_slug': 'slack'})
        OperationTool.objects.create(
            operation=op, tool=Tool.objects.get(slug='composio-slack'),
            action_slugs=['SLACK_SEND_MESSAGE'])

        prompt_body = append_to_body(op, skill.markdown_body)
        self.assertIn(INSTRUCTIONS_START, prompt_body)
        self.assertIn(INSTRUCTIONS_END, prompt_body)
        self.assertIn('Help the user', prompt_body)
        self.assertIn(GUIDANCE_START, prompt_body)
        self.assertIn(SEARCH_TOOL, prompt_body)
        self.assertIn('SLACK_SEND_MESSAGE', prompt_body)
        # Editor skill unchanged.
        skill.refresh_from_db()
        self.assertNotIn(SEARCH_TOOL, skill.markdown_body)
        self.assertNotIn(INSTRUCTIONS_START, skill.markdown_body)

    def test_operation_to_markdown_includes_runtime_note(self):
        org = Organization.objects.create(name='Acme', subdomain='acme-md')
        team = Team.objects.create(org=org, name='Eng', slug='eng')
        agent = Agent.objects.create(org=org, team=team, name='Bot', slug='bot')
        skill = Skill.objects.create(
            org=org, name='op', slug='op-md',
            markdown_body='Do the job.\n', body_html='<p>Do</p>')
        op = Operation.objects.create(
            org=org, agent=agent, name='Job', slug='job',
            description='when asked', skill=skill)
        Tool.objects.create(
            org=org, name='Slack', slug='composio-slack',
            kind=Tool.Kind.COMPOSIO, config={'toolkit_slug': 'slack'})
        OperationTool.objects.create(
            operation=op, tool=Tool.objects.get(slug='composio-slack'),
            action_slugs=['SLACK_SEND_MESSAGE'])

        md = operation_to_markdown(op, skill.markdown_body)
        self.assertIn(INSTRUCTIONS_START, md)
        self.assertIn('Do the job', md)
        self.assertIn(GUIDANCE_START, md)
        self.assertIn(SEARCH_TOOL, md)
        skill.refresh_from_db()
        self.assertNotIn(SEARCH_TOOL, skill.markdown_body)
        self.assertNotIn(INSTRUCTIONS_START, skill.markdown_body)


class AccessDraftTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.org = Organization.objects.create(name='Acme', subdomain='acme-a')
        self.user = User.objects.create_user(email='a@acme.test', password='x')
        OrgMember.objects.create(org=self.org, user=self.user, role=OrgMember.Role.OWNER)
        self.team = Team.objects.create(org=self.org, name='Eng', slug='eng')
        TeamMember.objects.create(team=self.team, user=self.user, role=TeamMember.Role.ADMIN)
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, name='Bot', slug='bot')
        self.integration = Integration.objects.create(
            org=self.org, toolkit_slug='slack', name='Slack',
            status=Integration.Status.CONNECTED)
        self.tool = IntegrationTool.objects.create(
            integration=self.integration, slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            name='Update message', is_enabled=True)

    def test_blocked_tool_drafts_team_admin_request(self):
        from integrations.service import IntegrationService
        IntegrationService.set_team_tool(self.team, self.tool, enabled=False)
        draft = draft_access_request(
            org_id=self.org.pk, team_id=self.team.pk, agent_id=self.agent.pk,
            user_id=self.user.pk, tool_slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            reason='Need to edit the dinner invite')
        self.assertTrue(draft.can_request)
        self.assertEqual(draft.approver, 'team admin')
        self.assertIn('Send request', draft.next_step)
        row = submit_access_request(user=self.user, draft=draft)
        self.assertIsNotNone(row)
        self.assertEqual(row.status, AccessRequest.Status.PENDING)
        self.assertIn('SLACK_UPDATES_A_SLACK_MESSAGE', row.note)

    def test_policy_allows_but_operation_missing_points_to_editor(self):
        from agents.models import Operation
        from skills.models import Skill
        skill = Skill.objects.create(
            org=self.org, name='support', slug='support',
            markdown_body='Help.\n', body_html='<p>Help</p>')
        op = Operation.objects.create(
            org=self.org, agent=self.agent, name='General Support',
            slug='general-support', skill=skill)
        # Owner / team admin / org admin → deep link to enable.
        self.agent.owner = self.user
        self.agent.save(update_fields=['owner'])
        draft = draft_access_request(
            org_id=self.org.pk, team_id=self.team.pk, agent_id=self.agent.pk,
            user_id=self.user.pk, tool_slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            reason='edit')
        self.assertFalse(draft.can_request)
        self.assertTrue(draft.can_enable)
        self.assertEqual(draft.approver, 'agent editor')
        self.assertEqual(draft.operation_name, 'General Support')
        self.assertIn('General Support', draft.speak)
        self.assertIn('Use entire app', draft.speak)
        self.assertTrue(draft.operation_tools_path.endswith('?tab=tools'))

    def test_pinned_without_slug_points_to_entire_app(self):
        from skills.models import Skill
        skill = Skill.objects.create(
            org=self.org, name='support-pin', slug='support-pin',
            markdown_body='Help.\n', body_html='<p>Help</p>')
        op = Operation.objects.create(
            org=self.org, agent=self.agent, name='General Support',
            slug='general-support-pin', skill=skill, is_enabled=True)
        stub = Tool.objects.create(
            org=self.org, name='Slack', slug='composio-slack',
            kind=Tool.Kind.COMPOSIO, config={'toolkit_slug': 'slack'})
        OperationTool.objects.create(
            operation=op, tool=stub, action_slugs=['SLACK_SEND_MESSAGE'])
        self.agent.owner = self.user
        self.agent.save(update_fields=['owner'])
        draft = draft_access_request(
            org_id=self.org.pk, team_id=self.team.pk, agent_id=self.agent.pk,
            user_id=self.user.pk, tool_slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            reason='edit')
        self.assertFalse(draft.can_request)
        self.assertTrue(draft.can_enable)
        self.assertIn('Use entire app', draft.speak)
        self.assertIn('pinned', draft.message)

    def test_member_cannot_enable_is_told_to_ask_admin(self):
        from agents.models import Operation
        from skills.models import Skill
        User = get_user_model()
        member = User.objects.create_user(email='m@acme.test', password='x')
        OrgMember.objects.create(org=self.org, user=member, role=OrgMember.Role.VIEWER)
        TeamMember.objects.create(
            team=self.team, user=member, role=TeamMember.Role.MEMBER)
        skill = Skill.objects.create(
            org=self.org, name='support2', slug='support2',
            markdown_body='Help.\n', body_html='<p>Help</p>')
        Operation.objects.create(
            org=self.org, agent=self.agent, name='General Support',
            slug='general-support-2', skill=skill)
        draft = draft_access_request(
            org_id=self.org.pk, team_id=self.team.pk, agent_id=self.agent.pk,
            user_id=member.pk, tool_slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            reason='edit')
        self.assertFalse(draft.can_request)
        self.assertFalse(draft.can_enable)
        self.assertEqual(draft.operation_public_id, '')
        self.assertIn('Ask the agent owner', draft.speak)
        self.assertIn('Use entire app', draft.speak)

    def test_whole_app_already_covers_slug(self):
        from skills.models import Skill
        skill = Skill.objects.create(
            org=self.org, name='support-wa', slug='support-wa',
            markdown_body='Help.\n', body_html='<p>Help</p>')
        op = Operation.objects.create(
            org=self.org, agent=self.agent, name='General Support',
            slug='general-support-wa', skill=skill, is_enabled=True)
        stub = Tool.objects.create(
            org=self.org, name='Slack', slug='composio-slack',
            kind=Tool.Kind.COMPOSIO, config={'toolkit_slug': 'slack'})
        OperationTool.objects.create(
            operation=op, tool=stub, action_slugs=None)
        draft = draft_access_request(
            org_id=self.org.pk, team_id=self.team.pk, agent_id=self.agent.pk,
            user_id=self.user.pk, tool_slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            reason='edit')
        self.assertFalse(draft.can_request)
        self.assertIn('already available', draft.message)

    def test_request_tool_access_tool_run_succeeds(self):
        """Regression: JSONField `= None` + CrewAI warnings filter used to crash."""
        from agents.access_tools import RequestToolAccessTool
        from integrations.service import IntegrationService
        IntegrationService.set_team_tool(self.team, self.tool, enabled=False)
        tool = RequestToolAccessTool(
            org_id=self.org.pk, team_id=self.team.pk,
            agent_id=self.agent.pk, user_id=self.user.pk)
        out = tool.run(
            tool_slug='SLACK_UPDATES_A_SLACK_MESSAGE',
            reason='Need to edit the dinner invite')
        self.assertTrue(out.startswith('ACCESS_REQUEST_DRAFT::'))
        self.assertIn('Tell the user', out)
        self.assertIn('SLACK_UPDATES_A_SLACK_MESSAGE', out)


class WholeAppAttachTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='Acme', subdomain='acme-wa')
        self.team = Team.objects.create(org=self.org, name='Eng', slug='eng')
        self.agent = Agent.objects.create(
            org=self.org, team=self.team, name='Bot', slug='bot')
        skill = Skill.objects.create(
            org=self.org, name='op', slug='op-wa',
            markdown_body='Help.\n', body_html='<p>Help</p>')
        self.op = Operation.objects.create(
            org=self.org, agent=self.agent, name='Help', slug='help', skill=skill)
        self.stub = Tool.objects.create(
            org=self.org, name='Slack', slug='composio-slack',
            kind=Tool.Kind.COMPOSIO, config={'toolkit_slug': 'slack'})

    def test_attach_platform_sets_null_action_slugs(self):
        from agents.operations import OperationService
        link = OperationService.attach_platform(self.op, 'slack')
        self.assertIsNotNone(link)
        self.assertIsNone(link.action_slugs)

    def test_sync_mode_app_opens_whole_app(self):
        from agents.operations import OperationService
        OperationTool.objects.create(
            operation=self.op, tool=self.stub,
            action_slugs=['SLACK_SEND_MESSAGE'])
        OperationService.sync_platform_actions(
            self.op, 'slack', [], mode='app')
        link = OperationTool.objects.get(operation=self.op, tool=self.stub)
        self.assertIsNone(link.action_slugs)

    def test_append_to_body_lists_whole_apps(self):
        OperationTool.objects.create(
            operation=self.op, tool=self.stub, action_slugs=None)
        body = append_to_body(self.op, 'Help.\n')
        self.assertIn('available in full', body)
        self.assertIn('`slack`', body)
        self.assertNotIn('Pinned actions', body)
