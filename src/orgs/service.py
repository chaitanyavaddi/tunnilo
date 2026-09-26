"""Reads for the console — the screen above the workspaces.

Org-spanning by definition, which is why it is here and not in a per-org app:
a query that crosses every workspace someone belongs to is the console's own
business, not any one organization's.
"""
from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from orgs.models import OrgMember, Organization

# How far back the "recently" figures look. One window, so two numbers on the
# same card always measure the same stretch of time.
WINDOW_DAYS = 30


class OrgService:

    @staticmethod
    def for_user(user, days=WINDOW_DAYS):
        """Every workspace this person belongs to, each with the handful of
        counts a card shows.

        Annotated in one query rather than looped per org — a console that
        gets slower with every client added is a console nobody opens.
        """
        since = timezone.now() - timedelta(days=days)
        orgs = (Organization.objects
                .filter(members__user=user)
                .annotate(
                    member_count=Count('members', distinct=True),
                    agent_count=Count('agents', distinct=True),
                    run_count=Count('chat_runs',
                                    filter=Q(chat_runs__started_at__gte=since), distinct=True),
                )
                .order_by('name'))

        roles = dict(OrgMember.objects.filter(user=user).values_list('org_id', 'role'))
        for org in orgs:
            org.my_role  = roles.get(org.pk, '')
            org.open_url = org.absolute_url('/dashboard/')
        return list(orgs)
