"""A ticket: one real piece of inbound work, and the conversation about it.

A task is the subject. Its chat is the conversation about that subject, which
is why the two are one aggregate: a Slack thread that mentions us becomes a
task, and every reply in that thread is a turn in the task's chat.

There is no planning phase. A task is in a queue until somebody — a person or
an agent — moves it, and it is perfectly normal for it to move backwards. What
there is never again is a ticket held out of sight while a crew interrogates
the requester about work it already knows how to do.
"""
from django.conf import settings
from django.db import models

from core.conversation import Origin
from core.models import BaseModel
from tasks.schedule import CronExpression, ScheduleKind


class TunnelTask(BaseModel):
    """One real unit of inbound work — a Slack thread where our bot got
    mentioned, or a ticket opened straight from the board.

    Named for this platform on purpose: CrewAI has a Task, django-q has a
    task, and this is neither.
    """

    class Status(models.TextChoices):
        IN_QUEUE    = 'in_queue',    'In Queue'
        IN_PROGRESS = 'in_progress', 'In Progress'
        NEED_HUMAN  = 'need_human',  'Need Human'
        SUCCESS     = 'success',     'Done'
        FAILED      = 'failed',      'Failed'

    # A ticket nobody is waiting on any more. Named because two different
    # layers ask the same question: the flow, deciding whether to advance at
    # all, and a step deciding whether its own closing status would overwrite
    # one an agent already set with a tool.
    SETTLED = (Status.SUCCESS, Status.FAILED)

    org   = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='work_items')
    team  = models.ForeignKey('teams.Team', on_delete=models.SET_NULL, null=True, blank=True, related_name='work_items')

    # Assigned to one agent, or to a whole roster. Never both — see
    # TunnelTaskService.route_to_agent / route_to_group, which clear the other.
    agent = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_work_items')
    group = models.ForeignKey('agents.AgentGroup', on_delete=models.SET_NULL, null=True, blank=True, related_name='tasks_routed')

    # The conversation about this ticket. Created with it, so a task always
    # has somewhere to be talked about — including before it has been routed,
    # which is exactly when a requester is most likely to say more.
    chat = models.OneToOneField('chats.Chat', on_delete=models.SET_NULL, null=True, blank=True, related_name='task')

    # Set right after creation from the row's own pk (TUN%03d) — piggybacks
    # on the DB's own auto-increment for uniqueness instead of a counter
    # table.
    ref = models.CharField(max_length=20, blank=True, default='')

    origin              = models.CharField(max_length=20, choices=Origin.choices, default=Origin.APP)
    source_channel      = models.ForeignKey('channels.ChannelConnection', on_delete=models.SET_NULL, null=True, blank=True, related_name='work_items')
    platform_channel_id = models.CharField(max_length=100, blank=True, default='', help_text='Platform-side channel id, e.g. a Slack channel id.')
    source_thread_key   = models.CharField(max_length=100, blank=True, default='', help_text='Platform-side thread id — same value for every mention in one thread, so only the first creates a task.')

    title    = models.CharField(max_length=300)
    raw_text = models.TextField(blank=True, default='')

    requester       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='requested_work_items')
    requester_email = models.CharField(max_length=254, blank=True, default='')

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_QUEUE)

    # Scheduling. The user picks a kind and a time; `cron_expression` is what
    # that choice compiles to (see tasks.schedule.CronExpression) and the only
    # field the runner reads.
    schedule_kind         = models.CharField(max_length=20, choices=ScheduleKind.choices, default=ScheduleKind.NONE)
    schedule_time         = models.TimeField(null=True, blank=True)
    schedule_weekday      = models.IntegerField(null=True, blank=True, help_text='0=Monday')
    schedule_day_of_month = models.IntegerField(null=True, blank=True)
    schedule_timezone     = models.CharField(max_length=64, blank=True, default='UTC')
    cron_expression       = models.CharField(max_length=100, blank=True, default='')
    next_run_at           = models.DateTimeField(null=True, blank=True)

    # One worker advances a ticket at a time. Several things legitimately ask
    # for an advance at once — the ticket being created, the routing step
    # writing its own opening message, a person replying — and without a claim
    # each becomes a separate crew kickoff answering the same question.
    # `flow_pending` is what stops that costing a reply: a run that could not
    # take the claim records that there is more to do, and the run that holds
    # it goes round again.
    flow_claimed_at = models.DateTimeField(null=True, blank=True)
    flow_pending    = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            # Only real Slack (etc.) threads need to dedupe — a ticket opened
            # straight from the board has no thread key, and unique_together
            # would have collided every one of those against a blank ''.
            models.UniqueConstraint(
                fields=['org', 'platform_channel_id', 'source_thread_key'],
                condition=models.Q(source_thread_key__gt=''),
                name='unique_task_per_thread',
            ),
        ]
        indexes = [
            models.Index(fields=['org', 'status'], name='task_org_status_idx'),
        ]

    def __str__(self):
        return f'{self.ref} — {self.title}'

    @property
    def assignee_label(self) -> str:
        if self.agent_id:
            return self.agent.name
        if self.group_id:
            return self.group.name
        return 'Unassigned'

    @property
    def is_settled(self):
        return self.status in TunnelTask.SETTLED

    @property
    def is_scheduled(self):
        return bool(self.cron_expression)

    @property
    def schedule_label(self):
        return CronExpression.describe(
            self.schedule_kind, self.schedule_time, self.schedule_weekday,
            self.schedule_day_of_month, self.cron_expression,
        )
