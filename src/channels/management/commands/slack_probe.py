"""Post to a real Slack channel from a laptop, to settle whether a custom
name and avatar actually stick.

Deliberately needs nothing but a token: no ChannelConnection, no org, no
database row, no deploy. The question it answers — does this workspace honour
chat:write.customize — is a fact about Slack and the app's installation, so
involving any of ours only adds ways to be wrong about it.

    export SLACK_BOT_TOKEN=xoxb-…          # or put it in .env.dev
    python manage.py slack_probe --channel C0C0PSJP24B

It opens one thread and replies to it several times under different
identities, then reports what Slack echoed back for each. Slack's own echo is
the only trustworthy answer: the call can succeed while the fields are
dropped, and no error code would ever tell you that.
"""
import os

from django.core.management.base import BaseCommand, CommandError

from core.avatars import agent_avatar_url

# Names picked to look like real agents in the thread, so the result is
# obvious in Slack as well as in this output.
PERSONAS = [
    ('Task Manager', 'avatar'),
    ('Orbit Specialist', 'avatar'),
    ('Research Bot', 'emoji'),
]

# The token is read from the environment, never taken as an argument: a
# command line ends up in shell history and in the process list.
TOKEN_VAR = 'SLACK_BOT_TOKEN'


class Command(BaseCommand):
    help = ('Post a threaded conversation to Slack under several different '
            'names and avatars, to check whether chat:write.customize works.')

    def add_arguments(self, parser):
        parser.add_argument('--channel', required=True, help=(
            'Channel id (C…/G…/D…) or a #name to look up. The bot has to be '
            'in it.'))
        parser.add_argument('--keep', action='store_true', help=(
            'Leave the thread in place. By default the probe deletes what it '
            'posted — though see the note about impersonated messages.'))

    def handle(self, *args, **options):

        token = os.environ.get(TOKEN_VAR, '').strip()
        if not token:
            raise CommandError(
                f'{TOKEN_VAR} is not set. `export {TOKEN_VAR}=xoxb-…` or add it '
                f'to .env.dev — not as an argument, which would put the token '
                f'in your shell history.')
        if not token.startswith('xoxb-'):
            self.stdout.write(self.style.WARNING(
                'That is not a bot token. Only bot tokens can customise a '
                'name or avatar — a user token (xoxp-) never can.'))

        client = WebClient(token=token)
        self._whoami(client)
        channel = self._resolve(client, options['channel'])

        try:
            parent = client.chat_postMessage(
                channel=channel,
                text='Identity probe — each reply below asks Slack for a different name and avatar.')
        except SlackApiError as exc:
            raise CommandError(f'Could not open a thread in {channel}: {_reason(exc)}')

        thread_ts = parent.data['ts']
        self.stdout.write(f'\nthread {thread_ts} in {channel}\n')

        posted, honoured = [], 0
        for name, kind in PERSONAS:
            identity = ({'icon_emoji': ':robot_face:'} if kind == 'emoji'
                        else {'icon_url': agent_avatar_url(name, fmt='png')})
            try:
                reply = client.chat_postMessage(
                    channel=channel, thread_ts=thread_ts,
                    text=f'This reply asked to appear as "{name}".',
                    username=name, **identity)
            except SlackApiError as exc:
                self.stdout.write(self.style.ERROR(
                    f'  {name:<20} REFUSED — {_reason(exc)}'))
                continue

            posted.append(reply.data['ts'])
            shown = self._shown_as(reply)
            if shown == name:
                honoured += 1
                self.stdout.write(self.style.SUCCESS(
                    f'  {name:<20} posted as "{shown}" ({kind})'))
            else:
                self.stdout.write(self.style.ERROR(
                    f'  {name:<20} IGNORED — Slack posted it as "{shown}" ({kind})'))

        self._verdict(honoured, len(PERSONAS))
        if not options['keep']:
            self._clean_up(client, channel, [thread_ts, *posted])

    def _whoami(self, client):
        try:
            response = client.auth_test()
        except SlackApiError as exc:
            raise CommandError(f'Slack rejected the token: {_reason(exc)}')
        scopes = [s.strip() for s in
                  (response.headers.get('x-oauth-scopes') or '').split(',') if s.strip()]
        self.stdout.write(f'token   — {response.data.get("user")} '
                          f'in {response.data.get("team")}')
        # The token's real scopes, which is what disagrees with the app console
        # exactly when a scope was granted but the app never reinstalled.
        has = 'chat:write.customize' in scopes
        self.stdout.write(
            self.style.SUCCESS('scopes  — chat:write.customize is on this token')
            if has else
            self.style.ERROR('scopes  — chat:write.customize is NOT on this token '
                             '(granting it in the console is not enough; reinstall the app)'))

    def _resolve(self, client, channel):
        """A #name into an id, for convenience. An id is passed straight
        through — looking it up needs read scopes this probe should not
        depend on."""
        if not channel.startswith('#'):
            return channel
        wanted = channel.lstrip('#')
        try:
            for page in client.conversations_list(
                    types='public_channel,private_channel', limit=1000):
                for row in page['channels']:
                    if row['name'] == wanted:
                        return row['id']
        except SlackApiError as exc:
            raise CommandError(
                f'Could not look up {channel}: {_reason(exc)}. Pass the channel '
                f'id instead — it is in the channel URL.')
        raise CommandError(f'No channel named {channel} that this bot can see.')

    def _shown_as(self, response) -> str:
        message = (response.data or {}).get('message', {})
        return (message.get('username')
                or message.get('bot_profile', {}).get('name')
                or '?')

    def _verdict(self, honoured, total):
        self.stdout.write('')
        if honoured == total:
            self.stdout.write(self.style.SUCCESS(
                'Custom identity works. If Slack still shows one name, you are '
                'looking at messages posted before it worked — the client keeps '
                'the authorship a message was rendered with. Check this new thread.'))
        elif honoured:
            self.stdout.write(self.style.WARNING(
                f'{honoured}/{total} honoured — the avatar kind matters here. '
                'Compare the emoji row against the image ones above.'))
        else:
            self.stdout.write(self.style.ERROR(
                'Slack ignored every custom identity. The token does not carry '
                'chat:write.customize in a form this workspace honours.'))

    def _clean_up(self, client, channel, timestamps):
        """Tidy up after ourselves, where Slack allows it.

        It often will not: chat.delete "has no accommodations for
        impersonation", so the very replies this probe exists to test are the
        ones that cannot be removed. Left in the thread rather than failing.
        """
        stuck = 0
        for ts in reversed(timestamps):
            try:
                client.chat_delete(channel=channel, ts=ts)
            except SlackApiError:
                stuck += 1
        if stuck:
            self.stdout.write(self.style.WARNING(
                f'\n{stuck} probe message(s) could not be deleted — Slack does not '
                'allow deleting messages posted under another identity. Remove them '
                'by hand, or use --keep next time.'))


def _reason(exc) -> str:
    response = getattr(exc, 'response', None)
    try:
        return response['error'] or str(exc)
    except (TypeError, KeyError):
        return str(exc)
