import logging

from channels.connections import wrap
from channels.connections.slack import SlackChannelConnection, SlackCredentials
from channels.models import ChannelConnection

logger = logging.getLogger(__name__)


class ChannelConnectionService:
    @staticmethod
    def get_connections(org):
        return ChannelConnection.objects.filter(org=org)

    @staticmethod
    def slack_connections():
        return ChannelConnection.objects.filter(
            platform=ChannelConnection.Platform.SLACK, is_active=True,
        ).select_related('org')

    @staticmethod
    def for_slack_team(team_id: str):
        """Which org owns a Slack workspace.

        The workspace id is what makes one webhook URL serve every tenant —
        it is stored at connect time from Slack's own auth.test, not from
        anything the org typed.
        """
        if not team_id:
            return None
        return ChannelConnectionService.slack_connections().filter(
            external_team_id=team_id).first()

    @staticmethod
    def connect_slack(org, user, data) -> ChannelConnection | None:
        """Verifies the token against Slack's own API before saving, so a bad
        token fails here instead of silently at the first webhook call."""
        identity = SlackChannelConnection.verify_token(data.bot_token)
        if identity is None:
            return None

        connection, _ = ChannelConnection.objects.update_or_create(
            org=org, platform=ChannelConnection.Platform.SLACK,
            defaults={
                'external_team_id': identity.get('team_id', ''),
                'external_team_name': identity.get('team', ''),
                'is_active': True,
                'created_by': user,
            },
        )
        connection.credentials = SlackCredentials(
            bot_token=data.bot_token, signing_secret=data.signing_secret).as_stored()
        connection.save(update_fields=['credentials_encrypted', 'updated_at'])
        return connection


class ChannelsService:
    """The one door the rest of the app knocks on to reach any connected
    platform — callers pass a use case + context, never a platform name, so
    tasks/crews/etc. never need to know Slack (or whatever comes next) exists."""

    @staticmethod
    def notify(org, use_case: str, **context):
        rows = list(ChannelConnection.objects.filter(org=org, is_active=True))
        if not rows:
            # The job ran, did nothing, and reported success — which is the
            # shape every "why was it not delivered?" takes. Saying so here
            # costs one line and answers it.
            logger.info('%s has no active connection, so %s goes nowhere.',
                        org.subdomain, use_case)
            return
        for row in rows:
            connection = wrap(row)
            if connection is None:
                logger.warning('No adapter for platform %r — %s not sent.',
                               row.platform, use_case)
                continue
            connection.notify(use_case, **context)

    @staticmethod
    def reply_to(message, text: str):
        """Answer an inbound message where it was said.

        For the one thing that has to be said before a ticket exists: turning
        a request down. Everything else a platform hears about hangs off a
        ticket and goes through `notify`.
        """
        row = ChannelConnection.objects.filter(
            pk=message.connection_id, is_active=True).first()
        connection = wrap(row) if row else None
        if connection is not None:
            connection.reply_in_thread(message.channel_id, message.thread_key, text)
