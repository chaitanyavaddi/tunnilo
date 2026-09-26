"""Work that happens on a schedule, without anybody asking for it.

A routine is a set of tasks run in order, on a schedule. Each step names
exactly one agent, and each step's output feeds the next. A run opens one
thread and every step in it becomes a real TunnelTask in that thread — so
scheduled work and asked-for work are the same thing on the board, in the
activity feed and in the agent's own history.

Not `flows.Pipeline`, which this replaces. That was a CrewAI flow graph:
@start/@listen/@router with trigger edges and and/or combinators, no schedule
and no run history. A branching graph is the right shape *inside* one step and
the wrong shape around a week of work.
"""
from django.conf import settings
from django.db import models

from core.models import BaseModel
from tasks.schedule import CronExpression, ScheduleKind


class Routine(BaseModel):
    """The chain itself, plus when it runs and where its runs are posted."""

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        PAUSED = 'paused', 'Paused'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='routines')
    team = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='routines')

    name        = models.CharField(max_length=200)
    slug        = models.SlugField(max_length=200)
    description = models.TextField(blank=True, default='')

    # Every routine has a named owner who keeps it current — the same rule
    # agents follow, and for the same reason: scheduled work that nobody owns
    # is scheduled work nobody notices has gone stale.
    owner  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                               null=True, blank=True, related_name='owned_routines')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PAUSED)

    # The same compile step a repeating task uses (tasks.schedule), so one
    # cron parser and one django-q2 registration serve both.
    schedule_kind         = models.CharField(max_length=20, choices=ScheduleKind.choices, default=ScheduleKind.NONE)
    schedule_time         = models.TimeField(null=True, blank=True)
    schedule_weekday      = models.IntegerField(null=True, blank=True, help_text='0=Monday')
    schedule_day_of_month = models.IntegerField(null=True, blank=True)
    schedule_timezone     = models.CharField(max_length=64, blank=True, default='UTC')
    cron_expression       = models.CharField(max_length=100, blank=True, default='')
    next_run_at           = models.DateTimeField(null=True, blank=True)

    # Where a run starts its thread — "Runs start a thread in #content".
    post_connection = models.ForeignKey('channels.ChannelConnection', on_delete=models.SET_NULL,
                                        null=True, blank=True, related_name='routines')
    post_channel_id   = models.CharField(max_length=100, blank=True, default='')
    post_channel_name = models.CharField(max_length=200, blank=True, default='')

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
    def schedule_label(self):
        return CronExpression.describe(
            self.schedule_kind, self.schedule_time, self.schedule_weekday,
            self.schedule_day_of_month, self.cron_expression,
        )

    @property
    def last_output(self) -> str:
        """What the final step hands to the finish line."""
        last = self.steps.order_by('-order', '-pk').first()
        return last.produces if last else ''

    @property
    def meta_line(self) -> str:
        """The one line under the routine name: when, how many steps, whose.

        One line and not three, because a header that lists every fact about a
        routine buries the flow underneath it.
        """
        parts = [self.schedule_label or 'No schedule yet',
                 f'{self.steps.count()} step{"" if self.steps.count() == 1 else "s"}']
        if self.owner_id:
            parts.append(f'Owned by {self.owner.display_name}')
        return ' · '.join(parts)


class RoutineStep(BaseModel):
    """One task, waiting to be made.

    A step names exactly one agent — never a group, which no longer exists,
    and never several, because "who did this step" has to have one answer for
    the next step to be able to say where its input came from.
    """

    routine = models.ForeignKey(Routine, on_delete=models.CASCADE, related_name='steps')
    order   = models.PositiveIntegerField(default=0)

    title        = models.CharField(max_length=300)
    instructions = models.TextField(blank=True, default='')
    agent        = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='routine_steps')

    # "Produces <output name>", and the connector under it reads "Passes
    # <output> to the next step". Naming the output is what makes the chain
    # readable without opening every step.
    produces = models.CharField(max_length=200, blank=True, default='')

    # "If stuck, asks <person>". Optional, and separate from the owner: the
    # person who can unblock one step is often not the person who owns the
    # whole routine.
    escalates_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='routine_escalations')

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return f'{self.routine.name} · {self.order + 1}. {self.title}'

    @property
    def previous_output(self) -> str:
        """What the step before this one produced — the label the connector
        above this step carries.

        A property rather than the template looking backwards through the
        loop, because "the step before" is a fact about the chain and a
        template that computes it will get it wrong at the first step.
        """
        earlier = (RoutineStep.objects
                   .filter(routine_id=self.routine_id, order__lt=self.order)
                   .order_by('-order', '-pk').first())
        return earlier.produces if earlier else 'the schedule'


class RoutineRun(BaseModel):
    """One execution: one thread, and a task per step inside it."""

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

    class Meta:
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['routine', '-started_at'], name='routinerun_recent_idx'),
        ]

    def __str__(self):
        return f'{self.routine.name} — {self.get_status_display()}'
