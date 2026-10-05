"""Work that happens on a schedule or from a Slack message, without anybody
asking for each piece one by one.

A routine is a chain of task templates. The trigger starts a run; each Task
step becomes a real TunnelTask in one thread; a Wait step pauses the chain.
Tools stay on operations — a routine only names who, what outcome, and when
to wait.
"""
import uuid

from django.conf import settings
from django.db import models

from core.models import BaseModel
from tasks.schedule import CronExpression, ScheduleKind


class Routine(BaseModel):
    """The chain itself, plus how it starts and where its runs are posted."""

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        PAUSED = 'paused', 'Paused'

    class TriggerKind(models.TextChoices):
        SCHEDULE = 'schedule', 'On a schedule'
        SLACK    = 'slack',    'Slack message'
        BOTH     = 'both',     'Schedule and Slack'

    class FinishMode(models.TextChoices):
        POST_THREAD  = 'post_thread',  'Post in the run thread'
        POST_CHANNEL = 'post_channel', 'Post in the channel'
        QUIET        = 'quiet',        'Stop quietly'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='routines')
    team = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='routines')

    # The routine page lives at /routines/?routine=<public_id> — an opaque
    # UUID, the same reasoning as agents.Agent.public_id: a rename never
    # breaks a bookmark and the id can't be guessed or enumerated.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)

    name        = models.CharField(max_length=200)
    slug        = models.SlugField(max_length=200)
    # Why this routine exists — shown under the name in the list, asked at create.
    goal        = models.TextField(blank=True, default='')
    description = models.TextField(blank=True, default='')

    # Every routine has a named owner who keeps it current — the same rule
    # agents follow, and for the same reason: scheduled work that nobody owns
    # is scheduled work nobody notices has gone stale.
    owner  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                               null=True, blank=True, related_name='owned_routines')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PAUSED)

    trigger_kind = models.CharField(max_length=20, choices=TriggerKind.choices,
                                    default=TriggerKind.SCHEDULE)

    # The same compile step a repeating task uses (tasks.schedule), so one
    # cron parser and one django-q2 registration serve both.
    schedule_kind         = models.CharField(max_length=20, choices=ScheduleKind.choices, default=ScheduleKind.NONE)
    schedule_time         = models.TimeField(null=True, blank=True)
    schedule_weekday      = models.IntegerField(null=True, blank=True, help_text='0=Monday · legacy single day')
    schedule_weekdays     = models.CharField(
        max_length=32, blank=True, default='',
        help_text='Comma-separated 0=Monday … 6=Sunday. Empty means every day when scheduled.',
    )
    schedule_day_of_month = models.IntegerField(null=True, blank=True)
    schedule_timezone     = models.CharField(max_length=64, blank=True, default='UTC')
    cron_expression       = models.CharField(max_length=100, blank=True, default='')
    next_run_at           = models.DateTimeField(null=True, blank=True)

    # Slack trigger: channel is post_channel_* below; match is how a message
    # qualifies. Kept as a short code rather than free text — the runtime
    # knows what "mention" means, a free-form string would not.
    slack_match = models.CharField(max_length=40, blank=True, default='mention')

    # Where a run starts its thread — "Runs start a thread in #content".
    post_connection = models.ForeignKey('channels.ChannelConnection', on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name='routines')
    post_channel_id   = models.CharField(max_length=100, blank=True, default='')
    post_channel_name = models.CharField(max_length=200, blank=True, default='')

    finish_mode = models.CharField(max_length=20, choices=FinishMode.choices,
                                   default=FinishMode.POST_THREAD)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, related_name='created_routines')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name

    @property
    def is_active(self):
        return self.status == Routine.Status.ACTIVE

    @property
    def uses_schedule(self) -> bool:
        return self.trigger_kind in (
            Routine.TriggerKind.SCHEDULE,
            Routine.TriggerKind.BOTH,
        )

    @property
    def uses_slack(self) -> bool:
        return self.trigger_kind in (
            Routine.TriggerKind.SLACK,
            Routine.TriggerKind.BOTH,
        )

    @property
    def is_schedule_trigger(self):
        return self.trigger_kind == Routine.TriggerKind.SCHEDULE

    @property
    def is_slack_trigger(self):
        return self.trigger_kind == Routine.TriggerKind.SLACK

    @property
    def is_both_trigger(self):
        return self.trigger_kind == Routine.TriggerKind.BOTH

    @property
    def weekday_set(self) -> set[int]:
        """Selected weekdays for the schedule UI. Empty → every day."""
        raw = (self.schedule_weekdays or '').strip()
        if raw:
            days = set()
            for part in raw.split(','):
                part = part.strip()
                if part.isdigit():
                    days.add(int(part))
            return days
        if self.schedule_weekday is not None:
            return {self.schedule_weekday}
        if self.schedule_kind == ScheduleKind.DAILY:
            return {0, 1, 2, 3, 4, 5, 6}
        return set()

    @property
    def weekday_summary(self) -> str:
        days = sorted(self.weekday_set)
        if not days or days == list(range(7)):
            return 'Every day'
        if days == [0, 1, 2, 3, 4]:
            return 'Weekdays'
        if days == [5, 6]:
            return 'Weekends'
        return f'{len(days)} days'

    @property
    def schedule_label(self):
        return CronExpression.describe(
            self.schedule_kind, self.schedule_time, self.schedule_weekday,
            self.schedule_day_of_month, self.cron_expression,
            weekdays=sorted(self.weekday_set) or None,
        )

    @property
    def trigger_label(self) -> str:
        """One line for the trigger card — schedule words, plus Slack on-demand."""
        schedule = (
            self.schedule_label
            if self.schedule_kind != ScheduleKind.NONE
            else 'No schedule yet'
        )
        if self.uses_slack:
            return f'{schedule} · also on demand from Slack'
        return schedule

    @property
    def finish_label(self) -> str:
        if self.finish_mode == Routine.FinishMode.QUIET:
            return 'Stop quietly'
        if self.finish_mode == Routine.FinishMode.POST_CHANNEL and self.post_channel_name:
            return f'Post the result in #{self.post_channel_name}'
        if self.post_channel_name:
            return f'Post the result in the run thread in #{self.post_channel_name}'
        return 'Post the result in the run thread'

    @property
    def last_output(self) -> str:
        """What the final step hands to the finish line."""
        last = self.steps.order_by('-order', '-pk').first()
        return last.produces if last else ''

    @property
    def meta_line(self) -> str:
        """The one line under the routine name: when, how many steps, whose."""
        n = self.steps.count()
        parts = [self.trigger_label,
                 f'{n} step{"" if n == 1 else "s"}']
        if self.owner_id:
            parts.append(f'Owned by {self.owner.display_name}')
        return ' · '.join(parts)


class RoutineStep(BaseModel):
    """One node in the chain — a Task for agents, or a Wait for time.

    Task steps can name one or more agents the same way a board task does.
    Collaboration notes for the task manager live on the step template and
    copy onto each run's task.
    """

    class Kind(models.TextChoices):
        WORK = 'work', 'Task'
        WAIT = 'wait', 'Wait'

    class WaitUnit(models.TextChoices):
        HOURS = 'hours', 'Hours'
        DAYS  = 'days',  'Days'

    routine = models.ForeignKey(Routine, on_delete=models.CASCADE, related_name='steps')
    order   = models.PositiveIntegerField(default=0)
    kind    = models.CharField(max_length=20, choices=Kind.choices, default=Kind.WORK)

    title        = models.CharField(max_length=300)
    instructions = models.TextField(blank=True, default='')
    # Legacy single-agent pointer — kept in sync with the first assigned agent
    # so older runtime code that still reads step.agent keeps working.
    agent        = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='routine_steps')
    agents       = models.ManyToManyField('agents.Agent', through='RoutineStepAgent',
                                          related_name='routine_step_templates', blank=True)
    coordination_notes = models.TextField(blank=True, default='')

    # Wait steps only.
    wait_amount = models.PositiveIntegerField(null=True, blank=True)
    wait_unit   = models.CharField(max_length=10, choices=WaitUnit.choices,
                                   blank=True, default=WaitUnit.HOURS)

    # UI copy: "Hands over <name>". Naming the outcome is what makes the chain
    # readable without opening every step, and what the next brief receives.
    produces = models.CharField(max_length=200, blank=True, default='')

    # "If stuck, asks <person>". Optional, and separate from the owner.
    escalates_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='routine_escalations')

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return f'{self.routine.name} · {self.order + 1}. {self.title}'

    @property
    def is_work(self):
        return self.kind == RoutineStep.Kind.WORK

    @property
    def is_wait(self):
        return self.kind == RoutineStep.Kind.WAIT

    @property
    def hands_over(self) -> str:
        return self.produces

    @property
    def assigned_agents(self) -> list:
        return [link.agent for link in
                self.step_agents.select_related('agent').order_by('order', 'pk')]

    @property
    def wait_label(self) -> str:
        if not self.wait_amount:
            return 'Wait — not set yet'
        unit = self.get_wait_unit_display().lower()
        if self.wait_amount == 1:
            unit = unit.rstrip('s')
        return f'Wait {self.wait_amount} {unit}'

    @property
    def previous_output(self) -> str:
        """What the step before this one produced — the connector label above."""
        earlier = (RoutineStep.objects
                   .filter(routine_id=self.routine_id, order__lt=self.order)
                   .order_by('-order', '-pk').first())
        return earlier.produces if earlier else 'the trigger'


class RoutineStepAgent(models.Model):
    """One agent assigned to a Task step template, in pick order."""

    step  = models.ForeignKey(RoutineStep, on_delete=models.CASCADE, related_name='step_agents')
    agent = models.ForeignKey('agents.Agent', on_delete=models.CASCADE,
                              related_name='routine_step_links')
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order', 'pk']
        unique_together = ('step', 'agent')

    def __str__(self):
        return f'{self.step_id} → {self.agent_id}'


class RoutineRun(BaseModel):
    """One execution: one thread, and a task per Work step inside it."""

    class Status(models.TextChoices):
        RUNNING = 'running', 'Running'
        SUCCESS = 'success', 'Done'
        FAILED  = 'failed',  'Failed'

    routine    = models.ForeignKey(Routine, on_delete=models.CASCADE, related_name='runs')
    status     = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    started_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='started_routine_runs')

    started_at  = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    # The thread this run opened. Every step's task posts into it, which is
    # what makes a run readable as one conversation rather than as five
    # unrelated tickets.
    platform_channel_id = models.CharField(max_length=100, blank=True, default='')
    thread_key          = models.CharField(max_length=100, blank=True, default='')

    # Which template step the runner is on (or waiting to resume after a Wait).
    current_step = models.ForeignKey(
        'RoutineStep', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='active_runs',
    )

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['routine', '-started_at'], name='routinerun_recent_idx'),
        ]

    def __str__(self):
        return f'{self.routine.name} — {self.get_status_display()}'
