from dataclasses import dataclass

from django.db import models

WEEKDAY_LABELS = (
    (0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'),
    (4, 'Friday'), (5, 'Saturday'), (6, 'Sunday'),
)

# crontab counts Sunday as 0; Python counts Monday as 0. One table rather than
# arithmetic, because the off-by-one here is the classic way a weekly schedule
# silently fires on the wrong day.
CRON_WEEKDAY = {0: 1, 1: 2, 2: 3, 3: 4, 4: 5, 5: 6, 6: 0}


class ScheduleKind(models.TextChoices):
    NONE    = 'none',    'Does not repeat'
    DAILY   = 'daily',   'Every day'
    WEEKLY  = 'weekly',  'Every week'
    MONTHLY = 'monthly', 'Every month'
    CUSTOM  = 'custom',  'Custom (cron)'


@dataclass(frozen=True)
class CronExpression:
    """The five-field crontab string behind a schedule the user picked from a
    dropdown.

    A value object rather than a field on the model: the UI only ever offers
    "every day at 09:00", and the cron string is a derived representation of
    that choice. Keeping the derivation in one place is what stops the two
    from drifting apart.
    """

    value: str

    def __str__(self):
        return self.value

    @classmethod
    def from_schedule(cls, kind, time=None, weekday=None, day_of_month=None,
                      custom='', weekdays=None) -> 'CronExpression':
        if kind == ScheduleKind.CUSTOM:
            return cls(custom.strip())
        if kind == ScheduleKind.NONE or time is None:
            return cls('')

        minute, hour = time.minute, time.hour
        days = _normalize_weekdays(weekdays, weekday)

        if kind == ScheduleKind.DAILY or days == list(range(7)):
            return cls(f'{minute} {hour} * * *')
        if kind == ScheduleKind.WEEKLY or days:
            cron_days = ','.join(str(CRON_WEEKDAY[d]) for d in days) if days else str(
                CRON_WEEKDAY.get(weekday if weekday is not None else 0, 1))
            return cls(f'{minute} {hour} * * {cron_days}')
        if kind == ScheduleKind.MONTHLY:
            return cls(f'{minute} {hour} {day_of_month or 1} * *')
        return cls('')

    @classmethod
    def describe(cls, kind, time=None, weekday=None, day_of_month=None,
                 custom='', weekdays=None) -> str:
        """The same schedule in the words the UI shows next to the dropdown."""
        if kind == ScheduleKind.NONE:
            return 'Does not repeat'
        if kind == ScheduleKind.CUSTOM:
            return f'Cron: {custom}' if custom else 'Custom'
        if time is None:
            return 'Not scheduled'

        clock = time.strftime('%-I:%M %p')
        days = _normalize_weekdays(weekdays, weekday)

        if kind == ScheduleKind.DAILY or days == list(range(7)):
            return f'Every day at {clock}'
        if days:
            labels = [dict(WEEKDAY_LABELS)[d] for d in days if d in dict(WEEKDAY_LABELS)]
            if len(labels) == 1:
                return f'Every {labels[0]} at {clock}'
            if len(labels) == 2:
                return f'Every {labels[0]} and {labels[1]} at {clock}'
            # Mon–Fri style when contiguous weekdays, else a short list.
            if days == [0, 1, 2, 3, 4]:
                return f'Weekdays at {clock}'
            if days == [5, 6]:
                return f'Weekends at {clock}'
            short = ', '.join(label[:3] for label in labels)
            return f'{short} at {clock}'
        if kind == ScheduleKind.WEEKLY:
            label = dict(WEEKDAY_LABELS).get(weekday if weekday is not None else 0, 'Monday')
            return f'Every {label} at {clock}'
        if kind == ScheduleKind.MONTHLY:
            return f'Day {day_of_month or 1} of every month at {clock}'
        return 'Not scheduled'


def _normalize_weekdays(weekdays, weekday) -> list[int]:
    """Stable, unique, sorted weekday ints from a list or legacy single day."""
    if weekdays:
        return sorted({int(d) for d in weekdays if d is not None and 0 <= int(d) <= 6})
    if weekday is not None:
        return [int(weekday)]
    return []
