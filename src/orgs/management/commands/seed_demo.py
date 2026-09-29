"""Seed a Meridian Social Media demo workspace.

    ./manage.py seed_demo
    ./manage.py seed_demo --flush-org   # wipe Meridian first, then reseed

Login: demo1@gmail.com / demo1@gmail.com  (password = email)
Org:   Meridian (meridian.lvh.me)
Team:  Social Media — Content Studio + Community Desk agents

Idempotent: safe to re-run. Composio apps (Slack, Gmail, Notion) are enabled
via the live catalogue when COMPOSIO_API_KEY is set; personal connection ids
for demo1 are restored so chat can exercise tools without re-OAuth.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from core.markdown import render_markdown


DEMO_EMAIL = 'demo1@gmail.com'
ORG_NAME = 'Meridian'
ORG_SUBDOMAIN = 'meridian'
TEAM_NAME = 'Social Media'
TEAM_SLUG = 'social-media'
TEAM_BIO = (
    'Campaigns, community, and the channel calendar. Agents draft, schedule, '
    'and keep replies warm without losing the brand voice.'
)

# Known Composio connected-account ids for demo1 (personal lane).
# Leave empty after a DB wipe — ca_ ids are bound to Composio user-N, and a
# fresh Django user is user-1. Restoring old ids 400s the whole session.
# Reconnect via Integrations instead.
DEMO_CONNECTIONS = {
    'slack': '',
    'gmail': '',
    'notion': '',
}

AGENTS = (
    {
        'name': 'Content Studio',
        'slug': 'content-studio',
        'role': 'Social content lead',
        'goal': (
            'Turn briefs into on-brand posts, threads, and captions ready to '
            'schedule or hand to a human for a final pass.'
        ),
        'apps': ('slack', 'gmail', 'notion'),
        'operations': (
            {
                'name': 'Draft a post',
                'slug': 'draft-a-post',
                'description': 'when someone needs a social post, caption, or thread',
                'markdown': (
                    '## Operation role\n'
                    'Write on-brand social posts from a short brief.\n\n'
                    '## Inputs\n'
                    'Channel (LinkedIn, X, Instagram, Slack), audience, angle, '
                    'any must-include links or CTAs.\n\n'
                    '## Actions\n'
                    '- Draft 1 primary option and 1 shorter alternate.\n'
                    '- Prefer Notion for brand voice notes when available.\n'
                    '- Use Slack only when the user asks to share a draft.\n\n'
                    '## Output\n'
                    'Ready-to-paste copy with a one-line why it fits the brief.\n\n'
                    '## Rules\n'
                    'No invented stats. Keep claims grounded in the brief.\n'
                ),
                'apps': ('notion', 'slack'),
            },
            {
                'name': 'Weekly calendar',
                'slug': 'weekly-calendar',
                'description': 'when someone wants a week of post ideas or a calendar',
                'markdown': (
                    '## Operation role\n'
                    'Propose a one-week social calendar from goals and themes.\n\n'
                    '## Inputs\n'
                    'Themes, campaigns in flight, blackout dates, channels.\n\n'
                    '## Actions\n'
                    '- Outline Mon–Fri ideas with channel + format.\n'
                    '- Pull context from Notion if a content plan exists.\n'
                    '- Email a summary only when asked.\n\n'
                    '## Output\n'
                    'A compact calendar table the team can drop into Notion.\n\n'
                    '## Rules\n'
                    'Do not schedule live posts without an explicit ask.\n'
                ),
                'apps': ('notion', 'gmail'),
            },
        ),
    },
    {
        'name': 'Community Desk',
        'slug': 'community-desk',
        'role': 'Community reply agent',
        'goal': (
            'Keep Meridian’s social channels warm: find mentions, draft replies, '
            'and flag anything that needs a human.'
        ),
        'apps': ('slack', 'gmail'),
        'operations': (
            {
                'name': 'Reply to mentions',
                'slug': 'reply-to-mentions',
                'description': 'when someone asks to answer comments or Slack mentions',
                'markdown': (
                    '## Operation role\n'
                    'Draft friendly, on-brand replies to mentions and comments.\n\n'
                    '## Inputs\n'
                    'The mention or thread, tone preference, any facts to include.\n\n'
                    '## Actions\n'
                    '- Look up people and threads in Slack when needed.\n'
                    '- Draft a reply; send only when the user clearly asks.\n'
                    '- Escalate angry or legal-risk threads instead of arguing.\n\n'
                    '## Output\n'
                    'A short reply plus a one-line risk note if anything is sensitive.\n\n'
                    '## Rules\n'
                    'Never invent company policy. Prefer a human handoff when unsure.\n'
                ),
                'apps': ('slack',),
            },
            {
                'name': 'Engagement digest',
                'slug': 'engagement-digest',
                'description': 'when someone wants a digest of recent engagement',
                'markdown': (
                    '## Operation role\n'
                    'Summarize recent community engagement worth a human look.\n\n'
                    '## Inputs\n'
                    'Time window, channels, what “important” means for this team.\n\n'
                    '## Actions\n'
                    '- Scan Slack for recent threads and reactions.\n'
                    '- Group into praise, questions, and risks.\n'
                    '- Email the digest only when asked.\n\n'
                    '## Output\n'
                    'A short bullet digest with links or message pointers.\n\n'
                    '## Rules\n'
                    'Do not mass-reply. Summarize first.\n'
                ),
                'apps': ('slack', 'gmail'),
            },
        ),
    },
)


class Command(BaseCommand):
    help = (
        'Seed Meridian · Social Media demo (demo1@gmail.com). '
        'Idempotent; use --flush-org to rebuild Meridian from scratch.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--flush-org', action='store_true',
            help='Delete the Meridian org (cascade) before seeding.',
        )
        parser.add_argument(
            '--email', default=DEMO_EMAIL,
            help=f'Demo user email (default {DEMO_EMAIL}).',
        )
        parser.add_argument(
            '--skip-integrations', action='store_true',
            help='Skip Composio enable/sync (agents still get stubs if present).',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        from orgs.models import Organization, OrgMember
        from teams.models import Team, TeamMember

        email = (options['email'] or DEMO_EMAIL).strip().lower()
        password = email  # password = email, as requested

        if options['flush_org']:
            deleted, _ = Organization.objects.filter(subdomain=ORG_SUBDOMAIN).delete()
            self.stdout.write(self.style.WARNING(
                f'Flushed Meridian ({deleted} related row(s)).'))

        user = self._user(email, password)
        org = self._org(user)
        team = self._team(org, user)

        OrgMember.objects.update_or_create(
            org=org, user=user,
            defaults={
                'role': OrgMember.Role.OWNER,
                'current_team': team,
            },
        )
        TeamMember.objects.update_or_create(
            team=team, user=user,
            defaults={'role': TeamMember.Role.ADMIN},
        )

        apps = {}
        if not options['skip_integrations']:
            apps = self._integrations(org, user, team)
        else:
            self.stdout.write('Skipping Composio integrations.')

        for spec in AGENTS:
            agent = self._agent(org, team, user, spec)
            for op_spec in spec['operations']:
                self._operation(agent, user, op_spec, apps)

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('Demo ready'))
        self.stdout.write(f'  Login   {email} / {password}')
        self.stdout.write(f'  Org     {org.name} → {org.absolute_url("/")}')
        self.stdout.write(f'  Team    {team.name}')
        self.stdout.write('  Agents  Content Studio, Community Desk')

    def _user(self, email, password):
        User = get_user_model()
        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                'name': 'Demo One',
                'is_staff': True,
                'is_superuser': True,
            },
        )
        user.name = user.name or 'Demo One'
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.set_password(password)
        user.save()
        self.stdout.write(('Created' if created else 'Updated') + f' user {email}')
        return user

    def _org(self, user):
        from orgs.models import Organization

        org, created = Organization.objects.update_or_create(
            subdomain=ORG_SUBDOMAIN,
            defaults={
                'name': ORG_NAME,
                'bio': 'Meridian — product storytelling and community.',
                'is_active': True,
            },
        )
        self.stdout.write(('Created' if created else 'Updated') + f' org {org.subdomain}')
        return org

    def _team(self, org, user):
        from teams.models import Team

        team, created = Team.objects.update_or_create(
            org=org, slug=TEAM_SLUG,
            defaults={
                'name': TEAM_NAME,
                'bio': TEAM_BIO,
                'created_by': user,
            },
        )
        self.stdout.write(('Created' if created else 'Updated') + f' team {team.name}')
        return team

    def _integrations(self, org, user, team):
        """Enable Slack / Gmail / Notion and restore demo1 personal accounts."""
        from integrations.service import IntegrationService
        from tools.models import Integration, IntegrationTool

        apps = {}
        for toolkit in ('slack', 'gmail', 'notion'):
            try:
                integration = IntegrationService.enable(org, user, toolkit)
            except Exception as exc:
                self.stdout.write(self.style.WARNING(
                    f'  Could not enable {toolkit}: {exc}'))
                continue

            account = DEMO_CONNECTIONS.get(toolkit) or ''
            if account:
                IntegrationService.mark_connected(
                    integration, connected_account_id=account,
                    user=user, lane='personal')
                self.stdout.write(f'  {toolkit}: connected ({account})')
            else:
                self.stdout.write(f'  {toolkit}: enabled (not connected)')

            # Make every team-enabled action available to Social Media.
            for tool in integration.tools.filter(
                    lane=IntegrationTool.Lane.PERSONAL, is_enabled=True):
                IntegrationService.set_team_tool(team, tool, enabled=True)

            apps[toolkit] = integration
        return apps

    def _agent(self, org, team, user, spec):
        from agents.models import Agent

        agent, created = Agent.objects.update_or_create(
            org=org, slug=spec['slug'],
            defaults={
                'team': team,
                'name': spec['name'],
                'role': spec['role'],
                'goal': spec['goal'],
                'owner': user,
                'created_by': user,
                'status': Agent.Status.LIVE,
                'visibility': Agent.Visibility.TEAM,
                'needs_republish': False,
            },
        )
        self.stdout.write(
            ('  +' if created else '  ·') + f' agent {agent.name}')
        return agent

    def _operation(self, agent, user, spec, apps):
        from agents.models import Operation
        from agents.operations import OperationService
        from core.naming import AutoName
        from skills.models import Skill
        from tools.models import Tool

        body = spec['markdown'].strip() + '\n'
        op = Operation.objects.filter(agent=agent, slug=spec['slug']).first()
        if op is None:
            taken = Skill.objects.filter(org=agent.org).values_list('slug', flat=True)
            skill = Skill.objects.create(
                org=agent.org,
                name=spec['name'][:64],
                slug=AutoName.unique_slug(
                    f'{agent.slug}-{spec["slug"]}', taken),
                description=spec.get('description', ''),
                markdown_body=body,
                body_html=render_markdown(body),
                status=Skill.Status.PUBLISHED,
                created_by=user,
            )
            order = Operation.objects.filter(agent=agent).count()
            op = Operation.objects.create(
                org=agent.org, agent=agent, name=spec['name'],
                slug=spec['slug'], description=spec.get('description', ''),
                skill=skill, order=order, is_enabled=True,
            )
            self.stdout.write(f'    + operation {op.name}')
        else:
            skill = op.skill
            skill.markdown_body = body
            skill.body_html = render_markdown(body)
            skill.status = Skill.Status.PUBLISHED
            skill.description = spec.get('description', '')
            skill.save()
            op.name = spec['name']
            op.description = spec.get('description', '')
            op.is_enabled = True
            op.save()
            self.stdout.write(f'    · operation {op.name}')

        for toolkit in spec.get('apps') or ():
            stub = Tool.objects.filter(
                org=agent.org, slug=f'composio-{toolkit}',
                kind=Tool.Kind.COMPOSIO, is_active=True,
            ).first()
            if stub is None and toolkit in apps:
                from integrations.service import IntegrationService
                IntegrationService._ensure_tool_stub(
                    agent.org, user, apps[toolkit])
                stub = Tool.objects.filter(
                    org=agent.org, slug=f'composio-{toolkit}').first()
            if stub is None:
                self.stdout.write(self.style.WARNING(
                    f'      no stub for {toolkit} — skip attach'))
                continue
            OperationService.attach_platform(op, toolkit)
