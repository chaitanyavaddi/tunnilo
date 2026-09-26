"""django-q entry points for talking to a platform.

Both directions run here rather than on the thread that caused them. Outbound,
because posting to Slack is a network round-trip that can hang, retry and fail,
and it must never block an SSE generator mid-reply or a request a person is
waiting on. Inbound, because working out who sent a message costs a round-trip
of its own and a platform gives us about three seconds to acknowledge.
"""
import logging

from agents.models import Agent
from channels.connections import wrap
from channels.events import ChannelEvents
from channels.models import ChannelConnection
from channels.service import ChannelsService
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService

logger = logging.getLogger(__name__)


def receive_callback(connection_id: int, callback: dict):
    """A verified platform callback, turned into a platform-neutral fact — or
    dropped, which is what happens to most of them.

    Subscribing to `message.channels` and friends means Slack sends us every
    message in every channel and DM the app is a member of, not only the part
    addressed to us. Almost all of it is two colleagues talking. That is the
    firehose, and it stops here rather than downstream, because everything
    past this point costs something that matters: `identify` is a call to the
    platform's API against a rate limit, and publishing writes a row to the
    events table that the activity feed then has to read past.

    Two things are worth going on with: a message addressed to us — a mention
    or a DM — and a reply in a thread some ticket already owns. Anything else
    is somebody else's conversation.
    """
    row = ChannelConnection.objects.filter(pk=connection_id, is_active=True).select_related('org').first()
    if row is None:
        return
    connection = wrap(row)
    message = connection.inbound(callback) if connection else None
    if message is None:
        return

    ours = TunnelTaskService.thread_is_known(row.org, message.channel_id, message.thread_key)
    if not ours and not message.addressed:
        return

    # Only a message about to open a request needs a sender resolved; a reply
    # lands on a ticket that already knows whose it is.
    if not ours:
        message = connection.identify(message)
    ChannelEvents.message_received(message, org=row.org)


def notify_task(org_id: int, use_case: str, task_id: int, text: str = '', agent_id: int = None):
    task = TunnelTask.objects.filter(pk=task_id, org_id=org_id).select_related('org').first()
    if task is None:
        logger.warning('Ticket %s is gone, so %s was never sent.', task_id, use_case)
        return
    agent = Agent.objects.filter(pk=agent_id).first() if agent_id else None
    ChannelsService.notify(task.org, use_case, task=task, text=text, agent=agent)
