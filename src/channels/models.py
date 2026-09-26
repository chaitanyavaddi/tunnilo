import json

from django.conf import settings
from django.db import models

from channels.crypto import decrypt_secret, encrypt_secret
from core.models import BaseModel


class ChannelConnection(BaseModel):
    """An org's link to one external comms platform — one row per platform
    per org.

    What each platform needs to authenticate differs (Slack wants a bot token
    and a signing secret; Telegram a bot token alone; WhatsApp a phone number
    id and a verify token), so the secrets are one encrypted blob rather than
    a column each. What the rest of the app filters and displays on — which
    platform, which workspace, is it live — stays plain, so no page render
    decrypts anything.
    """

    class Platform(models.TextChoices):
        SLACK    = 'slack',    'Slack'
        TELEGRAM = 'telegram', 'Telegram'
        WHATSAPP = 'whatsapp', 'WhatsApp'
        DISCORD  = 'discord',  'Discord'

    org      = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='channel_connections')
    platform = models.CharField(max_length=20, choices=Platform.choices)

    # The account this connection is for, as the platform itself reports it —
    # a Slack workspace, a Telegram bot, a WhatsApp business account. Stored
    # at connect time from the platform's own answer, never from what the org
    # typed, because it is what routes an inbound webhook to the right tenant.
    external_team_id   = models.CharField(max_length=100, blank=True, default='')
    external_team_name = models.CharField(max_length=200, blank=True, default='')

    # Encrypted JSON. Read through `credentials`; what belongs inside is the
    # platform's business — see channels.connections.slack.credentials.
    credentials_encrypted = models.TextField(blank=True, default='')

    is_active  = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_channel_connections')

    class Meta:
        unique_together = ('org', 'platform')

    def __str__(self):
        return f'{self.get_platform_display()} — {self.org}'

    @property
    def credentials(self) -> dict:
        raw = decrypt_secret(self.credentials_encrypted)
        if not raw:
            return {}
        try:
            stored = json.loads(raw)
        except ValueError:
            return {}
        return stored if isinstance(stored, dict) else {}

    @credentials.setter
    def credentials(self, values: dict):
        self.credentials_encrypted = encrypt_secret(json.dumps(values or {}))


class ChannelSubscription(BaseModel):
    """One agent answering in one channel — "Answers in #content".

    A row rather than a `slack_channels` column on Agent, because DECISIONS
    section 12 wants Teams, WhatsApp and Telegram behind the same interface
    later. A Slack-shaped column would have to be renamed or joined by a
    second one the moment the second platform lands; this shape already
    carries the connection, so it is the platform's business which one it is.

    The channel is stored as the platform's own id plus the name as it read at
    subscribe time. The id is what routing matches on, because a channel can
    be renamed and a subscription should survive that; the name is what the
    chip in the Config pane shows, because "#content" is what a person
    recognises and "C024BE91L" is not.
    """

    connection   = models.ForeignKey(ChannelConnection, on_delete=models.CASCADE, related_name='subscriptions')
    agent        = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, related_name='channel_subscriptions')

    external_channel_id   = models.CharField(max_length=100)
    external_channel_name = models.CharField(max_length=200, blank=True, default='')

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_subscriptions')

    class Meta:
        unique_together = ('connection', 'agent', 'external_channel_id')
        indexes = [
            models.Index(fields=['connection', 'external_channel_id'],
                         name='subscription_channel_idx'),
        ]

    def __str__(self):
        return f'{self.agent.name} in {self.label}'

    @property
    def label(self) -> str:
        """How the chip reads. Slack's own sigil, or the bare id if we never
        learned a name."""
        return f'#{self.external_channel_name}' if self.external_channel_name else self.external_channel_id
