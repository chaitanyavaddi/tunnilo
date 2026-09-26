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
                      custom='') -> 'CronExpression':
        if kind == ScheduleKind.CUSTOM:
            return cls(custom.strip())
        if kind == ScheduleKind.NONE or time is None:
            return cls('')

        minute, hour = time.minute, time.hour
        if kind == ScheduleKind.DAILY:
            return cls(f'{minute} {hour} * * *')
        if kind == ScheduleKind.WEEKLY:
            day = CRON_WEEKDAY.get(weekday if weekday is not None else 0, 1)
            return cls(f'{minute} {hour} * * {day}')
        if kind == ScheduleKind.MONTHLY:
            return cls(f'{minute} {hour} {day_of_month or 1} * *')
        return cls('')

    @classmethod
    def describe(cls, kind, time=None, weekday=None, day_of_month=None,
                 custom='') -> str:
        """The same schedule in the words the UI shows next to the dropdown."""
        if kind == ScheduleKind.NONE:
            return 'Does not repeat'
        if kind == ScheduleKind.CUSTOM:
            return f'Cron: {custom}' if custom else 'Custom'
        if time is None:
            return 'Not scheduled'

        clock = time.strftime('%H:%M')
        if kind == ScheduleKind.DAILY:
            return f'Every day at {clock}'
        if kind == ScheduleKind.WEEKLY:
            label = dict(WEEKDAY_LABELS).get(weekday if weekday is not None else 0, 'Monday')
            return f'Every {label} at {clock}'
        if kind == ScheduleKind.MONTHLY:
            return f'Day {day_of_month or 1} of every month at {clock}'
        return 'Not scheduled'
