"""Seed a Meridian Social Media demo workspace.

    ./manage.py seed_demo
    ./manage.py seed_demo --flush-org   # wipe Meridian first, then reseed
    ./manage.py seed_demo --with-tasks  # also open verifiable board tasks

Login: demo1@gmail.com / demo1@gmail.com  (password = email)
Org:   Meridian (meridian.lvh.me)
Team:  Social Media — Content Studio, Community Desk, Outbound Mailer,
       Docs Writer, Calendar Concierge, Sheets Analyst

Idempotent: safe to re-run. Composio apps (Slack, Gmail, Notion, Google Docs,
Sheets, Calendar) are enabled via the live catalogue when COMPOSIO_API_KEY is
set; personal connection ids for demo1 are restored so chat can exercise tools
without re-OAuth.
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
    'googledocs': '',
    'googlesheets': '',
    'googlecalendar': '',
}

# Toolkits to enable for Meridian (Connect in the UI if status is not connected).
DEMO_TOOLKITS = (
    'slack', 'gmail', 'notion', 'googledocs', 'googlesheets', 'googlecalendar',
)

AGENTS = (
    {
        'name': 'Content Studio',
        'slug': 'content-studio',
        'role': 'Social content lead',
        'goal': (
            'Turn briefs into on-brand posts, threads, and captions ready to '
            'schedule or hand to a human for a final pass.'
        ),
        'apps': ('slack', 'gmail', 'notion', 'googledocs'),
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
    {
        'name': 'Outbound Mailer',
        'slug': 'outbound-mailer',
        'role': 'Email specialist',
        'goal': (
            'Draft and send clear emails via Gmail. Prefer drafts unless the '
            'requester explicitly asks to send.'
        ),
        'apps': ('gmail',),
        'operations': (
            {
                'name': 'Draft or send email',
                'slug': 'draft-or-send-email',
                'description': 'when someone asks to email someone or draft a message',
                'markdown': (
                    '## Operation role\n'
                    'Write Gmail drafts and send only when clearly asked.\n\n'
                    '## Inputs\n'
                    'Recipient, subject, goal of the note, tone, any must-include facts.\n\n'
                    '## Actions\n'
                    '- Default to GMAIL_CREATE_EMAIL_DRAFT.\n'
                    '- Use GMAIL_SEND_EMAIL only when the user says send/deliver now.\n'
                    '- Fetch recent threads with GMAIL_FETCH_EMAILS when context helps.\n\n'
                    '## Output\n'
                    'Confirm what you drafted or sent: to, subject, and a one-line summary. '
                    'If it is a draft, say so and how to find it in Gmail.\n\n'
                    '## Rules\n'
                    'Never invent recipients. Prefer draft over send when unsure.\n'
                ),
                'apps': ('gmail',),
                'pins': (
                    'GMAIL_CREATE_EMAIL_DRAFT', 'GMAIL_SEND_EMAIL',
                    'GMAIL_FETCH_EMAILS', 'GMAIL_LIST_DRAFTS',
                ),
            },
        ),
    },
    {
        'name': 'Docs Writer',
        'slug': 'docs-writer',
        'role': 'Document specialist',
        'goal': (
            'Create and update Google Docs that the team can open and edit — '
            'briefs, playbooks, meeting notes, and outlines.'
        ),
        'apps': ('googledocs',),
        'operations': (
            {
                'name': 'Write a document',
                'slug': 'write-a-document',
                'description': 'when someone needs a Google Doc created or updated',
                'markdown': (
                    '## Operation role\n'
                    'Create useful Google Docs from a short brief.\n\n'
                    '## Inputs\n'
                    'Title, audience, structure wanted, any facts that must appear.\n\n'
                    '## Actions\n'
                    '- Prefer GOOGLEDOCS_CREATE_DOCUMENT_MARKDOWN for structured drafts.\n'
                    '- Otherwise GOOGLEDOCS_CREATE_DOCUMENT then update the body.\n'
                    '- Return the document title and link so the requester can open it.\n\n'
                    '## Output\n'
                    'Title, link (or document id), and a 2–3 line outline of what is inside.\n\n'
                    '## Rules\n'
                    'Do not invent company facts. Leave placeholders clearly marked.\n'
                ),
                'apps': ('googledocs',),
                'pins': (
                    'GOOGLEDOCS_CREATE_DOCUMENT_MARKDOWN', 'GOOGLEDOCS_CREATE_DOCUMENT',
                    'GOOGLEDOCS_UPDATE_DOCUMENT_MARKDOWN', 'GOOGLEDOCS_GET_DOCUMENT_BY_ID',
                ),
            },
        ),
    },
    {
        'name': 'Calendar Concierge',
        'slug': 'calendar-concierge',
        'role': 'Scheduling specialist',
        'goal': (
            'Create and update Google Calendar events the requester can see '
            'on their calendar immediately.'
        ),
        'apps': ('googlecalendar',),
        'operations': (
            {
                'name': 'Schedule an event',
                'slug': 'schedule-an-event',
                'description': 'when someone wants a calendar event created or updated',
                'markdown': (
                    '## Operation role\n'
                    'Put real events on Google Calendar.\n\n'
                    '## Inputs\n'
                    'Title, date/time (with timezone if given), duration, attendees, notes.\n\n'
                    '## Actions\n'
                    '- Create with GOOGLECALENDAR_CREATE_EVENT.\n'
                    '- Confirm time and title back to the requester.\n\n'
                    '## Output\n'
                    'Event title, when it is, and a confirmation the calendar was updated.\n\n'
                    '## Rules\n'
                    'Do not invent attendees. If time is ambiguous, ask once then propose.\n'
                ),
                'apps': ('googlecalendar',),
                'pins': (
                    'GOOGLECALENDAR_CREATE_EVENT', 'GOOGLECALENDAR_FIND_EVENT',
                    'GOOGLECALENDAR_EVENTS_LIST', 'GOOGLECALENDAR_LIST_CALENDARS',
                ),
            },
        ),
    },
    {
        'name': 'Sheets Analyst',
        'slug': 'sheets-analyst',
        'role': 'Spreadsheet specialist',
        'goal': (
            'Create and update Google Sheets trackers the team can open in Drive.'
        ),
        'apps': ('googlesheets',),
        'operations': (
            {
                'name': 'Build a tracker',
                'slug': 'build-a-tracker',
                'description': 'when someone needs a spreadsheet or tracker built',
                'markdown': (
                    '## Operation role\n'
                    'Create a Google Sheet with clear headers and a starter row.\n\n'
                    '## Inputs\n'
                    'Purpose of the sheet, columns wanted, any seed rows.\n\n'
                    '## Actions\n'
                    '- Create a spreadsheet and write headers + sample rows.\n'
                    '- Return the sheet title and link.\n\n'
                    '## Output\n'
                    'Title, link, and column list.\n\n'
                    '## Rules\n'
                    'Keep sheets small and readable. No fake metrics.\n'
                ),
                'apps': ('googlesheets',),
                'pins': (
                    'GOOGLESHEETS_CREATE_GOOGLE_SHEET1', 'GOOGLESHEETS_BATCH_UPDATE',
                    'GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND', 'GOOGLESHEETS_BATCH_GET',
                ),
            },
        ),
    },
)

# Sample board tasks. Prefer drafts / creates the requester can verify in
# Gmail, Docs, Calendar, or Sheets without surprising external recipients.
DEMO_TASKS = (
    {
        'title': 'Draft me a Gmail note about Meridian’s Q2 themes',
        'description': (
            'Create a Gmail DRAFT (do not send) to demo1@gmail.com.\n\n'
            'Subject: Meridian Q2 social themes — draft for review\n\n'
            'Body should briefly cover three themes we can post about in Q2: '
            'product storytelling, community wins, and behind-the-scenes craft. '
            'Keep it under 150 words, friendly tone.\n\n'
            'When done, tell me the subject and that it is in Drafts so I can '
            'open Gmail and verify.'
        ),
        'agent_slug': 'outbound-mailer',
    },
    {
        'title': 'Create a Google Doc: Meridian Social Playbook draft',
        'description': (
            'Create a new Google Doc titled '
            '"Meridian Social Playbook — Draft".\n\n'
            'Include short sections:\n'
            '1. Brand voice (3 bullets)\n'
            '2. Posting cadence (weekday rhythm)\n'
            '3. Escalation rules (when to hand to a human)\n\n'
            'Use placeholders where facts are missing. Return the doc title '
            'and link so I can open it in Drive and verify.'
        ),
        'agent_slug': 'docs-writer',
    },
    {
        'title': 'Put a content standup on my Google Calendar',
        'description': (
            'Create a Google Calendar event titled '
            '"Meridian content standup".\n\n'
            'Schedule it for tomorrow at 10:00 AM local time, 30 minutes, '
            'no extra attendees. Description: weekly check on drafts and '
            'community flags.\n\n'
            'Confirm the exact time you created so I can verify on Calendar.'
        ),
        'agent_slug': 'calendar-concierge',
    },
    {
        'title': 'Build a content tracker spreadsheet',
        'description': (
            'Create a Google Sheet titled '
            '"Meridian Content Tracker — Demo".\n\n'
            'Columns: Date | Channel | Topic | Owner | Status | Link\n'
            'Add 2 example rows with Status = Draft.\n\n'
            'Return the sheet title and link so I can open it in Drive.'
        ),
        'agent_slug': 'sheets-analyst',
    },
    {
        'title': 'Brief in Docs, then draft an email with the link',
        'description': (
            'Two-step collaboration:\n'
            '1) Docs Writer: create a Google Doc titled '
            '"Launch brief — community AMA" with a short outline '
            '(goal, audience, 5 talking points).\n'
            '2) Outbound Mailer: create a Gmail DRAFT to demo1@gmail.com '
            'with subject "Launch brief ready" and the doc link in the body.\n\n'
            'Do not send the email — draft only. Tell me both the doc link '
            'and that the draft is waiting in Gmail.'
        ),
        # Multi-agent: leave empty so Task Manager routes; coordination in brief.
        'agent_slug': None,
        'agent_slugs': ('docs-writer', 'outbound-mailer'),
    },
)


class Command(BaseCommand):
    help = (
        'Seed Meridian · Social Media demo (demo1@gmail.com). '
        'Idempotent; use --flush-org to rebuild Meridian from scratch. '
        'Use --with-tasks to open verifiable board tasks (Gmail draft, Doc, '
        'Calendar, Sheets).'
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
        parser.add_argument(
            '--with-tasks', action='store_true',
            help='Create sample board tasks for Gmail/Docs/Calendar/Sheets.',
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

        agents_by_slug = {}
        for spec in AGENTS:
            agent = self._agent(org, team, user, spec)
            agents_by_slug[agent.slug] = agent
            for op_spec in spec['operations']:
                self._operation(agent, user, op_spec, apps)

        tasks = []
        if options['with_tasks']:
            tasks = self._tasks(org, team, user, agents_by_slug)

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('Demo ready'))
        self.stdout.write(f'  Login   {email} / {password}')
        self.stdout.write(f'  Org     {org.name} → {org.absolute_url("/")}')
        self.stdout.write(f'  Team    {team.name}')
        self.stdout.write(
            '  Agents  ' + ', '.join(a['name'] for a in AGENTS))
        if tasks:
            self.stdout.write('  Tasks')
            for task in tasks:
                self.stdout.write(f'    · {task.ref} {task.title}')
            self.stdout.write(
                '  Tip     Keep a django-q worker running so tasks execute; '
                'verify drafts/docs/events in Gmail, Drive, Calendar.')
        else:
            self.stdout.write(
                '  Tip     Re-run with --with-tasks to open verifiable board work.')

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
        """Enable Gmail / Docs / Sheets / Calendar / Slack / Notion for Meridian."""
        from integrations.service import IntegrationService
        from tools.models import IntegrationTool

        apps = {}
        for toolkit in DEMO_TOOLKITS:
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
                status = getattr(integration, 'status', 'enabled')
                self.stdout.write(f'  {toolkit}: {status}')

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

        pins = list(spec.get('pins') or ())
        if pins:
            from tools.models import IntegrationTool
            ids = list(IntegrationTool.objects.filter(
                integration__org=agent.org,
                integration__toolkit_slug__in=spec.get('apps') or (),
                lane=IntegrationTool.Lane.PERSONAL,
                slug__in=pins,
                is_enabled=True,
            ).values_list('pk', flat=True))
            if ids:
                OperationService.sync_actions(op, ids)
                self.stdout.write(f'      pinned {len(ids)} actions')

    def _tasks(self, org, team, user, agents_by_slug):
        """Open verifiable tickets. Idempotent on title within Meridian."""
        from tasks.models import TunnelTask
        from tasks.service import TunnelTaskService

        created = []
        for spec in DEMO_TASKS:
            existing = TunnelTask.objects.filter(
                org=org, title=spec['title']).first()
            if existing is not None:
                self.stdout.write(f'  · task exists {existing.ref}')
                created.append(existing)
                continue

            slugs = spec.get('agent_slugs') or ()
            if spec.get('agent_slug'):
                slugs = (spec['agent_slug'],)
            agents = [agents_by_slug[s] for s in slugs if s in agents_by_slug]
            notes = ''
            if len(agents) > 1:
                notes = (
                    'Docs Writer creates the Google Doc first; '
                    'Outbound Mailer drafts the Gmail with the doc link. '
                    'Do not send — draft only.'
                )

            task = TunnelTaskService.create_ticket(
                org, team, user, spec['title'], spec['description'],
                agents=agents, notes=notes)
            self.stdout.write(f'  + task {task.ref} → {task.title}')
            created.append(task)
        return created
