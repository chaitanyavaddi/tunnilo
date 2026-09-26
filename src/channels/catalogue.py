"""Static list of platforms shown as cards on the Channels page — mirrors
engine.crewai_tools.catalogue's shape. Only Slack has a real connection class; the
others are listed so the page reads as a roadmap and adding one later is
just: write the class, register it in channels.connections, flip
`ready=True`.
"""
from dataclasses import dataclass

from channels.models import ChannelConnection

# Publishable (not secret) logo.dev token — meant to be embedded in an <img>
# src the same way a Stripe pk_ key is meant to sit in client-side code.
LOGO_DEV_TOKEN = 'pk_WTtD0ZgLR3iJ5vqZp5WyPA'


@dataclass(frozen=True)
class Entry:
    platform: str
    label: str
    blurb: str
    icon: str
    domain: str
    ready: bool = True


CATALOGUE = [
    Entry(ChannelConnection.Platform.SLACK,    'Slack',    "Get tagged in Slack and we'll turn it into a task.",       'hash',           'slack.com',    ready=True),
    Entry(ChannelConnection.Platform.TELEGRAM, 'Telegram', 'Connect a Telegram bot to this organisation.',             'send',           'telegram.org', ready=False),
    Entry(ChannelConnection.Platform.WHATSAPP, 'WhatsApp', 'Connect a WhatsApp Business number to this organisation.', 'message-square', 'whatsapp.com', ready=False),
    Entry(ChannelConnection.Platform.DISCORD,  'Discord',  'Connect a Discord bot to this organisation.',              'network',        'discord.com',  ready=False),
]


def describe(entry: Entry, connection=None) -> dict:
    return {
        'platform': entry.platform,
        'label': entry.label,
        'blurb': entry.blurb,
        'icon': entry.icon,
        # icon is the graceful-degradation fallback if this 404s or the
        # network's blocked — see partials/channels/channel_card.html.
        'logo_url': f'https://img.logo.dev/{entry.domain}?token={LOGO_DEV_TOKEN}&size=80',
        'ready': entry.ready,
        'connected': connection is not None,
        'connection': connection,
    }


def listing(org) -> list[dict]:
    connections = {c.platform: c for c in ChannelConnection.objects.filter(org=org)}
    return [describe(entry, connections.get(entry.platform)) for entry in CATALOGUE]
