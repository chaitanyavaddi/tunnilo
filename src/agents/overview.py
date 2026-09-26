"""What an agent is, and what it has actually been doing.

The Overview tab's whole data source. Kept apart from AgentService because
none of it is about managing an agent — it is about reading one, and the
questions it answers ("who are you", "how well do you work", "what are you
plugged into") each need a different corner of the platform.
"""
from datetime import timedelta

from django.db.models import Avg, Count, Max, Q
from django.utils import timezone

from chats.models import Chat, ChatMessage, ChatRun

# The window the activity block reports on. Seven days because that is the
# span someone can still remember — a month of numbers is a report, not an
# answer to "what have you been up to".
WINDOW_DAYS = 7


class AgentOverview:

    @staticmethod
    def activity(agent, days=WINDOW_DAYS):
        """What happened in the last `days`. One aggregate over runs, plus the
        message count, which lives on a different table."""
        since = timezone.now() - timedelta(days=days)
        runs = ChatRun.objects.filter(agent=agent, started_at__gte=since).aggregate(
            total=Count('pk'),
            succeeded=Count('pk', filter=Q(status=ChatRun.Status.SUCCEEDED)),
            failed=Count('pk', filter=Q(status=ChatRun.Status.FAILED)),
        )
        replies = ChatMessage.objects.filter(
            agent=agent, created_at__gte=since).count()
        return {
            'days': days,
            'runs': runs['total'] or 0,
            'succeeded': runs['succeeded'] or 0,
            'failed': runs['failed'] or 0,
            'replies': replies,
        }

    @staticmethod
    def reliability(agent):
        """All-time: how often it finishes what it starts, and how long it
        takes. A run still going is excluded from both — it has no outcome to
        count and no duration to average."""
        settled = ChatRun.objects.filter(agent=agent).exclude(
            status=ChatRun.Status.RUNNING)
        stats = settled.aggregate(
            total=Count('pk'),
            succeeded=Count('pk', filter=Q(status=ChatRun.Status.SUCCEEDED)),
            avg_ms=Avg('duration_ms'),
            last=Max('finished_at'),
        )
        total = stats['total'] or 0
        succeeded = stats['succeeded'] or 0
        avg_ms = stats['avg_ms']
        return {
            'total': total,
            'succeeded': succeeded,
            'failed': total - succeeded,
            # None, not 0: an agent that has never run has no success rate, and
            # showing 0% would read as "it fails every time".
            'rate': round(succeeded / total * 100) if total else None,
            'avg_label': AgentOverview._duration_label(avg_ms),
            'last_worked': stats['last'],
        }

    @staticmethod
    def _duration_label(ms):
        if not ms:
            return None
        return f'{int(ms)}ms' if ms < 1000 else f'{ms / 1000:.1f}s'

    @staticmethod
    def platforms(agent):
        """Where this agent is reachable from.

        Two different facts, deliberately not merged: an org's connections say
        what *could* reach it, and the origins on its own messages say what
        actually has. A Slack workspace nobody has used yet is worth showing,
        but not as if work were flowing through it.
        """
        from channels.models import ChannelConnection

        seen = set(
            ChatMessage.objects
            .filter(chat__agent=agent)
            .values_list('origin', flat=True)
            .distinct()
        )
        connections = list(ChannelConnection.objects.filter(org=agent.org))
        rows = [{
            'key': 'app',
            'label': 'In-app',
            'icon': 'message-square',
            'connected': True,
            'used': 'app' in seen,
        }]
        for conn in connections:
            rows.append({
                'key': conn.platform,
                'label': conn.get_platform_display(),
                'detail': conn.external_team_name,
                'icon': 'plug',
                'connected': True,
                'used': conn.platform in seen,
            })
        return rows

    @staticmethod
    def groups(agent):
        """The rosters this agent is on — where work reaches it as part of a
        team rather than by name."""
        from agents.models import AgentGroup
        return list(
            AgentGroup.objects.filter(group_agents__agent=agent)
            .distinct().order_by('name')
        )

    @staticmethod
    def recent_chats(agent, limit=4):
        return list(
            Chat.objects.filter(agent=agent, kind=Chat.Kind.DIRECT)
            .order_by('-updated_at')[:limit]
        )

    @staticmethod
    def events(agent, limit=8):
        """This agent's own trail, newest first — Event.Meta orders the other
        way because a thread reads downward."""
        from events.models import Event
        return list(
            Event.objects.filter(agent=agent)
            .select_related('task', 'org')
            .order_by('-created_at', '-pk')[:limit]
        )
