from dataclasses import dataclass
from datetime import datetime, time

from django.contrib import messages

from agents.models import Agent
from tasks.models import TunnelTask
from tasks.schedule import WEEKDAY_LABELS, ScheduleKind

TIME_FORMAT = '%H:%M'
WEEKDAYS = {value for value, _ in WEEKDAY_LABELS}
# Nothing exotic — five whitespace-separated fields is the whole contract
# between the "custom" option and django-q's own scheduler.
CRON_FIELDS = 5


@dataclass
class TaskCreateSchema:
    title: str
    description: str
    agent_id: int | None

    @classmethod
    def from_post(cls, request) -> "TaskCreateSchema":
        POST = request.POST
        raw_agent = POST.get('agent_id', '').strip()
        obj = cls(
            title       = POST.get('title', '').strip(),
            description = POST.get('description', '').strip(),
            agent_id    = int(raw_agent) if raw_agent.isdigit() else None,
        )
        obj._request = request
        return obj

    def is_valid_title(self) -> bool:
        if not self.title:
            messages.error(self._request, 'Title is required')
            return False
        return True

    def is_valid_agent(self, org) -> bool:
        if self.agent_id is None:
            return True
        if not Agent.objects.filter(pk=self.agent_id, org=org).exists():
            messages.error(self._request, 'Pick an agent from this org')
            return False
        return True

    def is_valid(self, org) -> bool:
        results = [
            self.is_valid_title(),
            self.is_valid_agent(org),
        ]
        return all(results)  # Run ALL validators, not short-circuit


@dataclass
class TaskStatusUpdateSchema:
    status: str

    @classmethod
    def from_post(cls, request) -> "TaskStatusUpdateSchema":
        obj = cls(status=request.POST.get('status', '').strip())
        obj._request = request
        return obj

    def is_valid(self) -> bool:
        if self.status not in TunnelTask.Status.values:
            messages.error(self._request, 'Invalid status')
            return False
        return True


@dataclass
class TaskScheduleSchema:
    """The repeat control on the task pane.

    Field names match TunnelTaskService.set_schedule's expectations exactly,
    so the service can copy them straight across without a translation layer.
    The cron string is never asked for except under "custom" — every other
    option compiles to one (tasks.schedule.CronExpression), which is the whole
    point of offering a dropdown instead of a cron box.
    """
    schedule_kind: str
    schedule_time: time | None
    schedule_weekday: int | None
    schedule_day_of_month: int | None
    schedule_timezone: str
    cron_expression: str

    @classmethod
    def from_post(cls, request) -> "TaskScheduleSchema":
        POST = request.POST
        raw_weekday = POST.get('schedule_weekday', '').strip()
        raw_day     = POST.get('schedule_day_of_month', '').strip()
        obj = cls(
            schedule_kind         = POST.get('schedule_kind', '').strip(),
            schedule_time         = cls._parse_time(POST.get('schedule_time', '').strip()),
            schedule_weekday      = int(raw_weekday) if raw_weekday.isdigit() else None,
            schedule_day_of_month = int(raw_day) if raw_day.isdigit() else None,
            schedule_timezone     = POST.get('schedule_timezone', '').strip() or 'UTC',
            cron_expression       = POST.get('cron_expression', '').strip(),
        )
        obj._request = request
        return obj

    @staticmethod
    def _parse_time(value: str):
        """<input type="time"> sends HH:MM, or HH:MM:SS where the browser
        offers seconds. Anything else is treated as "no time given" and caught
        by is_valid_schedule_time."""
        for fmt in (TIME_FORMAT, '%H:%M:%S'):
            try:
                return datetime.strptime(value, fmt).time()
            except ValueError:
                continue
        return None

    @property
    def needs_time(self) -> bool:
        return self.schedule_kind in (
            ScheduleKind.DAILY, ScheduleKind.WEEKLY, ScheduleKind.MONTHLY,
        )

    def is_valid_schedule_kind(self) -> bool:
        if self.schedule_kind not in ScheduleKind.values:
            messages.error(self._request, 'Pick how often this should repeat')
            return False
        return True

    def is_valid_schedule_time(self) -> bool:
        if self.needs_time and self.schedule_time is None:
            messages.error(self._request, 'Pick a time of day')
            return False
        return True

    def is_valid_schedule_weekday(self) -> bool:
        if self.schedule_kind != ScheduleKind.WEEKLY:
            return True
        if self.schedule_weekday not in WEEKDAYS:
            messages.error(self._request, 'Pick a day of the week')
            return False
        return True

    def is_valid_schedule_day_of_month(self) -> bool:
        if self.schedule_kind != ScheduleKind.MONTHLY:
            return True
        if self.schedule_day_of_month is None or not 1 <= self.schedule_day_of_month <= 31:
            messages.error(self._request, 'Pick a day of the month between 1 and 31')
            return False
        return True

    def is_valid_cron_expression(self) -> bool:
        if self.schedule_kind != ScheduleKind.CUSTOM:
            return True
        if len(self.cron_expression.split()) != CRON_FIELDS:
            messages.error(self._request, 'A cron expression has five fields, e.g. "0 9 * * 1"')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_schedule_kind(),
            self.is_valid_schedule_time(),
            self.is_valid_schedule_weekday(),
            self.is_valid_schedule_day_of_month(),
            self.is_valid_cron_expression(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
