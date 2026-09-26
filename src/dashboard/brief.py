"""The Home brief's sentence, worked out once.

DECISIONS section 10 gives the rules, and they are rules rather than
suggestions because this is the first thing anybody reads:

  - at most three clauses;
  - in order: work done, time saved, then what waits on you;
  - the last clause is always what waits on the user;
  - routines count as tasks;
  - time saved is estimated from a per-operation typical manual time set by
    the owner, and **until that exists the clause is hidden** rather than
    filled with an invented number.

That last one is the whole reason this is a service and not a template. A
made-up saving is the one figure a sceptical reader will check, and getting
it wrong costs more than leaving it out.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

PERIODS = {
    'week':  ('This week', 7),
    'month': ('This month', 30),
    'all':   ('All time', None),
}
DEFAULT_PERIOD = 'month'


@dataclass
class Clause:
    """One line of the sentence: a lead-in, an icon tile, and the fact."""
    text: str
    icon: str
    tone: str = 'neutral'      # neutral | brand | success | ivory
    lead: str = ''
    tail: str = ''


@dataclass
class Brief:
    greeting: str
    period_label: str
    clauses: list = field(default_factory=list)


def _greeting(now, name):
    """Morning / afternoon / evening, and the date. Named if we know it —
    "Good morning, Dana" is a different sentence from "Good morning"."""
    hour = now.hour
    part = 'morning' if hour < 12 else ('afternoon' if hour < 18 else 'evening')
    who = f', {name.split()[0]}' if name else ''
    return f'Good {part}{who} · {now:%A, %b %-d}'


def _human_minutes(minutes: int) -> str:
    """"about 20 minutes", "about 36 hours". Deliberately vague: the number
    is an estimate built from per-operation guesses, and rendering it as
    "36.4 hours" would claim a precision it does not have."""
    if minutes < 90:
        return f'about {minutes} minutes'
    hours = round(minutes / 60)
    if hours < 40:
        return f'about {hours} hour{"" if hours == 1 else "s"}'
    days = round(hours / 8)
    return f'about {days} working day{"" if days == 1 else "s"}'


def build(org, user, team=None, period=DEFAULT_PERIOD) -> Brief:
    from agents.models import Operation
    from tasks.models import TaskAgent, TunnelTask

    label, days = PERIODS.get(period, PERIODS[DEFAULT_PERIOD])
    now = timezone.now()
    since = now - timedelta(days=days) if days else None

    tasks = TunnelTask.objects.filter(org=org)
    if team is not None:
        tasks = tasks.filter(team=team)
    if since is not None:
        tasks = tasks.filter(created_at__gte=since)

    done = tasks.filter(status=TunnelTask.Status.SUCCESS)
    ran = done.count()

    clauses = [Clause(
        text=f'ran {ran} task{"" if ran == 1 else "s"}',
        icon='tasks', tone='brand', lead='Your agents',
    )]

    # Time saved, only if somebody has actually estimated it. A single
    # operation with no typical_manual_minutes does not sink the clause — but
    # nothing estimated at all does, because then the total is zero for the
    # wrong reason.
    minutes = 0
    for link in TaskAgent.objects.filter(task__in=done).select_related('agent'):
        estimate = (Operation.objects
                    .filter(agent=link.agent, typical_manual_minutes__isnull=False)
                    .values_list('typical_manual_minutes', flat=True).first())
        minutes += estimate or 0
    if minutes:
        clauses.append(Clause(
            text=f'saved you {_human_minutes(minutes)}.',
            icon='clock', lead='and',
        ))

    # Always last, and always present: what is waiting on this person.
    waiting = _waiting_on(org, user, team)
    if waiting:
        # The verb agrees too. "1 approval are waiting on you" is the kind of
        # sentence that makes a reader trust nothing else on the page.
        noun = 'approval' if waiting == 1 else 'approvals'
        verb = 'is' if waiting == 1 else 'are'
        clauses.append(Clause(
            text=f'{waiting} {noun} {verb} waiting on you.',
            icon='sparkles', tone='ivory',
        ))
    else:
        clauses.append(Clause(
            text='Nothing is waiting on you', icon='check', tone='success',
            tail='right now.',
        ))

    return Brief(greeting=_greeting(now, getattr(user, 'name', '')),
                 period_label=label, clauses=clauses)


def _waiting_on(org, user, team=None) -> int:
    """Approvals this person owes a decision on.

    Deliberately not filtered by team. An approval blocks an agent mid-run,
    and hiding one because you happened to be looking at a different team
    would leave it blocked with nobody told.
    """
    from tasks.approvals import ApprovalService
    return ApprovalService.waiting_on(org, user)
