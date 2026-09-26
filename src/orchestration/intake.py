"""Where a request enters the flow.

Two doors, one journey. A person types in the app, or they say something on a
platform we are connected to; either way a ticket exists afterwards and the
flow takes it from there.

This is the only place orchestration meets the integration context, and it
meets it as a value — channels.inbound.InboundMessage — never as a
ChannelConnection or a Slack payload. The translation, including the lookup
that turns a platform user id into an email, happened on the other side of
that seam.
"""
from django.conf import settings

from channels.inbound import InboundMessage
from channels.service import ChannelsService
from chats.services import ChatService
from core.conversation import Origin
from orgs.models import Organization
from tasks.events import TaskEvents
from tasks.service import TunnelTaskService


# Said to somebody we cannot place. Deliberately tells them what to do about
# it: a request that vanishes without a word is the worst outcome, and the fix
# is usually that their Slack email and their account email differ.
UNKNOWN_SENDER = (
    "I can't open a request for you — I don't recognise this Slack account as "
    'a member of a team here. Ask an admin to add the address on this Slack '
    'profile, then mention me again.'
)


class ChannelIntake:
    """Turns an inbound platform message into a request or a reply."""

    @staticmethod
    def receive(message: InboundMessage):
        org = Organization.objects.filter(pk=message.org_id).first()
        if org is None or not message.is_usable:
            return None

        existing = TunnelTaskService.find_by_thread_key(
            org, message.channel_id, message.thread_key)
        if existing is not None:
            return ChannelIntake._append_reply(existing, message)
        if not message.addressed:
            # An unaddressed reply in a thread we know nothing about is not a
            # new request — only a mention or a DM opens one.
            return None

        if not ChannelIntake._may_open(org, message):
            return None

        task, _ = TunnelTaskService.get_or_create_from_mention(org, message)
        return task

    @staticmethod
    def _may_open(org, message) -> bool:
        """Whether this sender is allowed to start work.

        A shared Slack channel can hold anyone, so by default they have to be
        someone we can place: opening work for a stranger both spends this
        org's budget and lands with no team to route through, since the
        managers who route it are assembled from the requester's own teams.

        REQUIRE_KNOWN_SENDER off lifts that, for the window before a workspace
        has granted the scope that returns an email at all — where everybody
        looks like a stranger and the gate would turn the whole workspace away.
        The ticket is opened with no requester, which the flow already handles.
        """
        if not settings.REQUIRE_KNOWN_SENDER:
            return True

        requester, team = TunnelTaskService.resolve_requester(org, message.sender_email)
        if requester is not None and team is not None:
            return True
        ChannelsService.reply_to(message, UNKNOWN_SENDER)
        return False

    @staticmethod
    def _append_reply(task, message):
        """A follow-up in a conversation we already own.

        A ticket has its chat from birth, so this is nearly always a message.
        The fallback is the one case where it is not — a ticket whose chat
        could not be reached — and it still has to reach the flow, or a
        declined ticket is a dead end: the decline invites a reply, the reply
        arrives, and nothing ever runs again.
        """
        if task.chat_id is None:
            task.raw_text = f'{task.raw_text}\n{message.text}'.strip()
            task.save(update_fields=['raw_text', 'updated_at'])
            TaskEvents.amended(task, message.text)
            return task
        ChatService.add_user_message(
            task.chat, message.text, user=task.requester,
            origin=message.origin, task=task, external_ref=message.message_key)
        return task


class AppIntake:
    """The same journey, started by someone typing in the app."""

    @staticmethod
    def reply(task, text, user):
        if task.chat_id is None:
            return None
        return ChatService.add_user_message(
            task.chat, text, user=user, origin=Origin.APP, task=task)
