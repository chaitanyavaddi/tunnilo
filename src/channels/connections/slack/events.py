"""Slack's Events API vocabulary, read into ours.

Modelled on Slack's own events reference: one entry per event type we
understand, saying how to find the thread it belongs to and whether it is
addressed to us. Everything else Slack sends is ignored by omission rather
than by a chain of ifs — subscribing to a new event is a row here, not a
branch somewhere.

https://docs.slack.dev/reference/events
"""
import re
from dataclasses import dataclass

# Slack renders a mention as <@U123> and a channel link as <#C123|general>.
# The leading run of mentions is how our bot got addressed — "<@U123> do the
# thing" is one ask, and the prefix is not part of it.
MENTION_PREFIX = re.compile(r'^(\s*<@[A-Z0-9]+>\s*)+')
USER_LINK      = re.compile(r'<@([A-Z0-9]+)(?:\|[^>]*)?>')
CHANNEL_LINK   = re.compile(r'<#[A-Z0-9]+\|([^>]*)>')
URL_LINK       = re.compile(r'<(https?://[^|>]+)(?:\|([^>]*))?>')


@dataclass(frozen=True)
class Reading:
    """How one Slack event type is read.

    `addressed` says whether this event can open a request on its own. A
    mention and a DM can; a plain reply in a channel thread cannot — it only
    matters when we already own that thread.
    """
    addressed: bool
    # Where the thread's ids live. Most events carry them at the top level of
    # the event; assistant threads nest them one level down.
    nest: str = ''


READINGS = {
    # A person tagged the bot in a channel — the ordinary way a request starts.
    'app_mention': Reading(addressed=True),
    # A direct message. `message` covers message.im/.channels/.groups/.mpim;
    # which one it was is `channel_type`, resolved below.
    'message': Reading(addressed=False),
    # Slack's own assistant surface: opening the pane is an addressed opening
    # even before anything is typed.
    'assistant_thread_started': Reading(addressed=True, nest='assistant_thread'),
}

# `message` with one of these subtypes is Slack bookkeeping — a join notice, an
# edit, a deletion — not somebody saying something.
IGNORED_SUBTYPES = {
    'message_changed', 'message_deleted', 'channel_join', 'channel_leave',
    'bot_message', 'thread_broadcast', 'message_replied', 'assistant_app_thread',
}

DM = 'im'


class SlackEventReader:
    """One inbound Slack event, read without guessing.

    Takes the *outer* callback (so `team_id` and `authorizations` are in
    reach) and answers the few questions the rest of the platform asks.
    """

    def __init__(self, callback: dict):
        self.callback = callback or {}
        self.event = self.callback.get('event') or {}
        self.reading = READINGS.get(self.event.get('type'))
        self._ids = (self.event.get(self.reading.nest) or {}) if (self.reading and self.reading.nest) else self.event

    @property
    def team_id(self) -> str:
        """Which Slack workspace this came from — the only thing that says
        which org owns it, since the webhook URL is the same for everyone."""
        return self.callback.get('team_id') or self.event.get('team') or ''

    @property
    def is_understood(self) -> bool:
        if self.reading is None:
            return False
        if self.event.get('subtype') in IGNORED_SUBTYPES:
            return False
        # Our own replies come back as message events. Answering them would
        # put the bot in a conversation with itself.
        return not self._is_ours()

    @property
    def channel_id(self) -> str:
        return self._ids.get('channel') or self._ids.get('channel_id') or ''

    @property
    def thread_key(self) -> str:
        """The id every message in one Slack thread shares. A top-level
        message has none yet, and is its own thread's first turn."""
        return self._ids.get('thread_ts') or self._ids.get('ts') or ''

    @property
    def message_key(self) -> str:
        return self._ids.get('ts') or self._ids.get('event_ts') or ''

    @property
    def user_id(self) -> str:
        return self._ids.get('user') or self._ids.get('user_id') or ''

    @property
    def addressed(self) -> bool:
        """Whether this is something said *to* us. A DM always is, whatever
        its event type; otherwise it is the reading's own answer."""
        return self.reading.addressed or self.event.get('channel_type') == DM

    @property
    def text(self) -> str:
        """What the person actually wrote, with Slack's markup unwound.

        Left as our own plain text rather than Slack's mrkdwn: this is the
        string an agent reads and the one we store, and it has to mean the
        same thing whichever platform it arrived from.
        """
        raw = self._ids.get('text') or ''
        raw = MENTION_PREFIX.sub('', raw)
        raw = CHANNEL_LINK.sub(r'#\1', raw)
        raw = USER_LINK.sub('', raw)
        raw = URL_LINK.sub(lambda m: m.group(2) or m.group(1), raw)
        return raw.strip()

    def _is_ours(self) -> bool:
        """A message Slack attributes to a bot, or to the app itself.

        `bot_id` catches any bot. `authorizations` is Slack's own answer to
        "which install is this event for" — when the author is that install's
        own bot user, the event is our own reply echoing back.
        """
        if self.event.get('bot_id'):
            return True
        authorized = (self.callback.get('authorizations') or [{}])[0]
        return bool(authorized.get('user_id')) and authorized.get('user_id') == self.user_id
