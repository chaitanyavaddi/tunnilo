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
