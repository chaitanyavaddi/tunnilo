"""POST shapes for the routine flow editor.

Each schema is one form's worth of fields — kept small so a view can ask
"is this valid?" without re-implementing the same parsing three times.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time

from routines.models import Routine, RoutineStep
from tasks.schedule import ScheduleKind


COMMON_TIMEZONES = (
    'UTC',
    'America/New_York',
    'America/Chicago',
    'America/Denver',
    'America/Los_Angeles',
    'Europe/London',
    'Europe/Paris',
    'Asia/Kolkata',
    'Asia/Singapore',
    'Asia/Tokyo',
    'Australia/Sydney',
)


def _int_or_none(raw: str):
    raw = (raw or '').strip()
    return int(raw) if raw.isdigit() else None


def _parse_time(raw: str) -> time | None:
    """Accept '7:00 AM', '07:00', '7:00' — whatever the schedule UI posts."""
    raw = (raw or '').strip()
    if not raw:
        return None
    for fmt in ('%I:%M %p', '%H:%M', '%I:%M%p', '%H:%M:%S'):
        try:
            return datetime.strptime(raw, fmt).time()
        except ValueError:
            continue
    return None


def _parse_weekdays(post) -> list[int]:
    if hasattr(post, 'getlist'):
        raw = post.getlist('schedule_weekdays')
    else:
        raw = post.get('schedule_weekdays') or []
        if isinstance(raw, str):
            raw = [p for p in raw.split(',') if p.strip()]
    days = sorted({int(v) for v in raw if str(v).isdigit() and 0 <= int(v) <= 6})
    return days


def _parse_agent_ids(post) -> list[int]:
    ids: list[int] = []
    if hasattr(post, 'getlist'):
        for key in ('agents', 'agent'):
            for v in post.getlist(key):
                if str(v).isdigit():
                    ids.append(int(v))
    else:
        for key in ('agents', 'agent'):
            raw = post.get(key)
            if raw is None:
                continue
            if isinstance(raw, (list, tuple)):
                ids.extend(int(v) for v in raw if str(v).isdigit())
            elif str(raw).isdigit():
                ids.append(int(raw))
    # Preserve order, drop duplicates.
    seen, out = set(), []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


@dataclass(frozen=True)
class AddStepData:
    kind: str

    @classmethod
    def from_post(cls, post) -> AddStepData:
        kind = (post.get('kind') or RoutineStep.Kind.WORK).strip()
        return cls(kind=kind)

    def is_valid(self) -> bool:
        return self.kind in RoutineStep.Kind.values


@dataclass(frozen=True)
class StepUpdateData:
    title: str
    instructions: str
    produces: str
    coordination_notes: str
    agent_ids: list[int]
    wait_amount: int | None
    wait_unit: str

    @classmethod
    def from_post(cls, post) -> StepUpdateData:
        return cls(
            title=(post.get('title') or '').strip(),
            instructions=(post.get('instructions') or post.get('description') or '').strip(),
            produces=(post.get('produces') or post.get('hands_over') or '').strip(),
            coordination_notes=(post.get('coordination_notes') or '').strip(),
            agent_ids=_parse_agent_ids(post),
            wait_amount=_int_or_none(post.get('wait_amount', '')),
            wait_unit=(post.get('wait_unit') or RoutineStep.WaitUnit.HOURS).strip(),
        )

    def is_valid_for(self, kind: str) -> bool:
        if kind == RoutineStep.Kind.WORK:
            return bool(self.title)
        if kind == RoutineStep.Kind.WAIT:
            if self.wait_amount is None or self.wait_amount < 1:
                return False
            return self.wait_unit in RoutineStep.WaitUnit.values
        return False


@dataclass(frozen=True)
class TriggerUpdateData:
    trigger_kind: str
    schedule_time: time | None
    schedule_weekdays: list[int]
    schedule_timezone: str
    slack_match: str
    post_channel_id: str
    post_channel_name: str

    @classmethod
    def from_post(cls, post) -> TriggerUpdateData:
        channel = (post.get('post_channel_name') or '').strip().lstrip('#')
        # Toggle in the schedule UI: on → both (schedule + Slack on demand).
        slack_on = (post.get('slack_on_demand') or '').strip().lower() in (
            '1', 'true', 'on', 'yes',
        )
        kind = (post.get('trigger_kind') or Routine.TriggerKind.SCHEDULE).strip()
        if slack_on:
            kind = Routine.TriggerKind.BOTH
        elif kind == Routine.TriggerKind.BOTH:
            kind = Routine.TriggerKind.SCHEDULE
        # Slack-only is no longer offered — treat as schedule + on-demand.
        if kind == Routine.TriggerKind.SLACK:
            kind = Routine.TriggerKind.BOTH
        return cls(
            trigger_kind=kind,
            schedule_time=_parse_time(post.get('schedule_time', '')),
            schedule_weekdays=_parse_weekdays(post),
            schedule_timezone=(post.get('schedule_timezone') or 'UTC').strip() or 'UTC',
            slack_match=(post.get('slack_match') or 'mention').strip() or 'mention',
            post_channel_id=(post.get('post_channel_id') or '').strip(),
            post_channel_name=channel,
        )

    @property
    def schedule_kind(self) -> str:
        if not self.schedule_weekdays:
            return ScheduleKind.NONE
        if set(self.schedule_weekdays) == set(range(7)):
            return ScheduleKind.DAILY
        return ScheduleKind.WEEKLY

    def is_valid(self) -> bool:
        if self.trigger_kind not in Routine.TriggerKind.values:
            return False
        # Always requires a schedule now (Slack is an add-on toggle).
        if not self.schedule_weekdays or self.schedule_time is None:
            return False
        return True


@dataclass(frozen=True)
class ReorderStepData:
    step_ids: list[int]

    @classmethod
    def from_post(cls, post) -> ReorderStepData | None:
        raw = (post.get('order') or '').strip()
        if not raw:
            return None
        ids = []
        for part in raw.split(','):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
        if not ids:
            return None
        return cls(step_ids=ids)
