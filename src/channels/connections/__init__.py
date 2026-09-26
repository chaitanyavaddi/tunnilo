"""Which class speaks which medium.

The only place a row's `platform` becomes real behavior — every other app
reaches a connection through `wrap`, never through a platform-specific import
of its own. Adding a medium is a package beside this one and a line in the
table.
"""
from channels.connections.slack import SlackChannelConnection
from channels.models import ChannelConnection
from channels.platform import ChannelPlatform

PLATFORMS = {
    ChannelConnection.Platform.SLACK: SlackChannelConnection,
}


def wrap(row: ChannelConnection) -> ChannelPlatform | None:
    platform = PLATFORMS.get(row.platform)
    return platform(row) if platform else None
