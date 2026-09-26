"""Why isn't Slack working — answered from the deployment itself.

Every layer between a mention and a reply can fail quietly, and each failure
looks the same from Slack: nothing happens. This walks them in order and says
which one is broken, so the answer comes from the running system rather than
from reasoning about it.
"""
from django.conf import settings
from django.core.management.base import BaseCommand
from django_q.models import Failure
from slack_sdk.errors import SlackApiError

from channels.connections.slack import SlackChannelConnection
from core.avatars import agent_avatar_url
from channels.service import ChannelConnectionService
from core.conversation import Origin
from events.models import Event
from tasks.models import TunnelTask

# What Slack answers when it will not let a message wear a custom name, from
# chat.postMessage's own error table. Naming them beats "REFUSED" on its own,
# because they want opposite fixes: one is a scope, one is an invitation, and
# one is a workspace policy no amount of code will get around.
IDENTITY_HINTS = {
    'send_on_behalf_not_allowed':
        '              the token cannot post under another identity. This is the '
        'chat:write.customize one — grant it, then REINSTALL the app.',
    'missing_scope':
        '              chat:write.customize is not on this token. Granting it in '
        'the console is not enough; the app has to be reinstalled.',
    'not_in_channel':
        '              the bot is not in that channel — /invite it. Nothing to do '
        'with identity.',
    'restricted_action':
        '              a workspace policy blocks this, not a scope. An admin has '
        'to allow it.',
}

# Everything the integration needs Slack to let it do.
NEEDED = [
    'app_mentions:read', 'chat:write', 'chat:write.customize',
    'users:read', 'users:read.email',
    'im:history', 'channels:history', 'groups:history', 'mpim:history',
]


class Command(BaseCommand):
    help = ("Check the Slack integration end to end: the connection, its "
            "scopes, whether mentions are arriving, and whether a reply can "
            "actually be posted.")

    def add_arguments(self, parser):
        parser.add_argument('--channel', default=None, help=(
            'Post a real test message to this Slack channel id. The only way '
            'to prove outbound works; use a channel the bot is in.'))
        parser.add_argument('--as', dest='persona', default=None, help=(
            'Also post under this name and avatar, the way an agent does. '
            'Slack does not document what it returns when chat:write.customize '
            'is absent, so the only way to know is to try it.'))

    def handle(self, *args, **options):
        rows = list(ChannelConnectionService.slack_connections())
        if not rows:
            return self._fail('No active Slack connection. Connect one at Channels → Slack.')

        for row in rows:
            self.stdout.write(self.style.MIGRATE_HEADING(
                f'\n{row.org.subdomain} — workspace {row.external_team_id or "?"}'))
            self._settings()
            granted = self._identity(row)
            self._scopes(granted)
            self._inbound(row)
            self._jobs()
            if options['channel']:
                self._outbound(row, options['channel'])
                if options['persona']:
                    self._as_agent(row, options['channel'], options['persona'])
            else:
                self.stdout.write('  outbound  — not tested (pass --channel C… to post for real)')

    def _as_agent(self, row, channel_id, name):
        """Post the way an agent does, and report exactly what Slack says.

        This is the one thing the reference does not answer: whether a missing
        chat:write.customize is refused or quietly ignored. Measuring beats
        reasoning about it, and the answer differs per workspace anyway — an
        app with the Agents & AI feature enabled may be held to its own
        identity regardless of the scope.
        """
        try:
            response = SlackChannelConnection(row).api().client().chat_postMessage(
                channel=channel_id,
                text=f'Identity check — this should appear as "{name}".',
                username=name,
                icon_url=agent_avatar_url(name, fmt='png'),
            )
        except SlackApiError as exc:
            error = (exc.response or {}).get('error', exc)
            self._fail(f'  identity  — REFUSED: {error}')
            self.stdout.write(IDENTITY_HINTS.get(
                error, '              agent replies fall back to the bot, so they still '
                       "arrive — they just do not wear the agent's name"))
            return

        # Slack may accept the call and ignore the fields, which is the
        # outcome no error code would ever tell you about. Its own echo of the
        # message is the only honest answer.
        posted = (response.data or {}).get('message', {})
        shown = posted.get('username') or posted.get('bot_profile', {}).get('name', '?')
        if shown == name:
            self.stdout.write(self.style.SUCCESS(f'  identity  — posted as "{shown}"'))
        else:
            self._fail(f'  identity  — accepted but IGNORED: posted as "{shown}", not "{name}"')
            self.stdout.write('              the scope is not on this token. Granting it in the '
                              'console is not enough — reinstall the app.')

    def _jobs(self):
        """Everything past the webhook happens on the worker, so a worker that
        cannot run a job is indistinguishable from Slack being broken.

        The give-away is version skew: web and worker run the same image, and
        when only one is redeployed the new web enqueues work the old worker
        has never heard of. "Function … is not defined" and "unexpected
        keyword argument" both mean exactly that — restart the worker.
        """
        recent = Failure.objects.order_by('-started')[:5]
        if not recent:
            self.stdout.write(self.style.SUCCESS('  jobs      — no recent failures'))
            return

        self._fail(f'  jobs      — {len(recent)} recent failure(s):')
        stale = False
        for job in recent:
            reason = str(job.result or '').split(':')[0].strip().replace('\n', ' ')[:90]
            self.stdout.write(f'              {job.func} — {reason}')
            stale = stale or 'is not defined' in reason or 'unexpected keyword' in reason
        if stale:
            self.stdout.write(self.style.WARNING(
                '              ^ the worker is running older code than the web container. '
                'Redeploy/restart the worker service — they share one image and have to '
                'move together.'))

    def _settings(self):
        gate = settings.REQUIRE_KNOWN_SENDER
        self.stdout.write(f'  settings  — REQUIRE_KNOWN_SENDER={gate}, '
                          f'EMAIL_ENABLED={settings.EMAIL_ENABLED}')
        if gate:
            self.stdout.write(
                '              a sender with no matching account here is declined; '
                'set REQUIRE_KNOWN_SENDER=false to let anyone ask')

    def _identity(self, row):
        """auth.test proves the token works and, in its headers, says exactly
        which scopes Slack thinks it has — which is the ground truth a console
        screenshot is not."""
        try:
            response = SlackChannelConnection(row).api().client().auth_test()
        except Exception as exc:
            self._fail(f'  token     — REJECTED: {exc}')
            return []
        data = response.data
        self.stdout.write(self.style.SUCCESS(
            f'  token     — ok, posting as {data.get("user")} ({data.get("user_id")})'))
        return [s.strip() for s in (response.headers.get('x-oauth-scopes') or '').split(',') if s.strip()]

    def _scopes(self, granted):
        if not granted:
            self.stdout.write('  scopes    — Slack did not report any (cannot check)')
            return
        missing = [s for s in NEEDED if s not in granted]
        if missing:
            self._fail(f'  scopes    — MISSING {", ".join(missing)}')
            self.stdout.write('              add them in OAuth & Permissions, then REINSTALL '
                              'the app — the stored token keeps the old scopes until you do')
        else:
            self.stdout.write(self.style.SUCCESS('  scopes    — all present'))

    def _inbound(self, row):
        """Whether mentions are reaching us at all. Distinguishes "Slack is not
        calling us" from "we are dropping it" from "we acted on it"."""
        received = Event.objects.filter(
            org=row.org, type='channels:message_received').order_by('-pk')[:5]
        tasks = TunnelTask.objects.filter(org=row.org, origin=Origin.SLACK).order_by('-pk')[:5]

        self.stdout.write(f'  inbound   — {len(received)} recent message(s) understood, '
                          f'{len(tasks)} ticket(s) from Slack')
        if not received:
            self.stdout.write(
                '              nothing arrived. Either Slack is not calling the webhook '
                '(check Event Subscriptions is enabled and the Request URL is verified), '
                'or the worker is not running — see the qcluster container.')
        for task in tasks:
            self.stdout.write(f'              {task.ref} {task.phase}/{task.status} '
                              f'— {task.title[:48]}')

        # A ticket with no platform thread cannot be replied to on Slack, and
        # that is silent by nature: the job runs, posts nothing, and reports
        # success. Worth naming, because it is the likeliest reason a reply
        # "was never delivered".
        orphaned = TunnelTask.objects.filter(
            org=row.org, origin=Origin.SLACK, platform_channel_id='').count()
        if orphaned:
            self._fail(f'              {orphaned} Slack ticket(s) carry no channel id — '
                       'nothing can be posted back to those')

    def _outbound(self, row, channel_id):
        """The only honest test: post for real and report what Slack says."""
        try:
            SlackChannelConnection(row).api().client().chat_postMessage(
                channel=channel_id, text='Tunnel connectivity check — you can ignore this.')
        except SlackApiError as exc:
            error = (exc.response or {}).get('error', exc)
            self._fail(f'  outbound  — REFUSED: {error}')
            if error == 'not_in_channel':
                self.stdout.write('              invite the bot: /invite @<your app> in that channel')
            elif error == 'missing_scope':
                self.stdout.write('              the token predates a scope — reinstall the app')
            return
        self.stdout.write(self.style.SUCCESS('  outbound  — posted ok'))

    def _fail(self, message):
        self.stdout.write(self.style.ERROR(message))
