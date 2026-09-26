"""Exactly one worker advances a ticket at a time."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from tasks.models import TunnelTask

# A run that died without releasing its claim must not block a ticket forever.
# Comfortably longer than a crew kickoff, short enough that a crashed worker
# does not strand a request for the rest of the day.
CLAIM_STALE_AFTER = timedelta(minutes=10)


class FlowClaim:
    """The lock a re-entrant lifecycle needs and a single-run engine does not.

    An UPDATE with the condition in its WHERE clause, so the database decides
    the winner — portable across sqlite and Postgres, and correct across
    processes in a way an in-memory lock could never be.
    """

    @staticmethod
    def take(task) -> bool:
        now = timezone.now()
        won = (TunnelTask.objects
               .filter(pk=task.pk)
               .filter(Q(flow_claimed_at__isnull=True)
                       | Q(flow_claimed_at__lt=now - CLAIM_STALE_AFTER))
               .update(flow_claimed_at=now, flow_pending=False))
        if won:
            return True
        # Someone else is mid-run. Leave a note rather than a second kickoff.
        TunnelTask.objects.filter(pk=task.pk).update(flow_pending=True)
        return False

    @staticmethod
    def release(task) -> bool:
        """Hands the claim back. True when something asked for an advance
        while this run held it, and the caller should go round again."""
        row = TunnelTask.objects.filter(pk=task.pk).values('flow_pending').first()
        TunnelTask.objects.filter(pk=task.pk).update(flow_claimed_at=None, flow_pending=False)
        return bool(row and row['flow_pending'])
