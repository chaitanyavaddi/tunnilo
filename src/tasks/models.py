"""A ticket: one real piece of inbound work, and the conversation about it.

A task is the subject. Its chat is the conversation about that subject, which
is why the two are one aggregate: a Slack thread that mentions us becomes a
task, and every reply in that thread is a turn in the task's chat.

There is no planning phase. A task is in a queue until somebody — a person or
an agent — moves it, and it is perfectly normal for it to move backwards. What
there is never again is a ticket held out of sight while a crew interrogates
the requester about work it already knows how to do.

Work is assigned to one or more agents. Either the requester picks them, or —
only if they did not — the task manager does. There is no agent group any
more: a group coupled agents globally, so editing one silently changed every
task and routine that used it. When several agents are needed, they are picked
per task and the requester writes `coordination_notes` for the task manager
saying how to split it.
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

    class Kind(models.TextChoices):
        WORK         = 'work',         'Work'
        # "What can you do?" — a question about the place, not work to plan.
        # Routing decides this, and it has to persist: a follow-up reply days
        # later re-enters the flow and must still be answered by the
        # introduction crew rather than planned as a job.
        #
        # This used to be recorded by routing the task to a hidden "group"
        # whose only purpose was to be recognised later. With groups gone, the
        # fact is simply stored as what it is.
        INTRODUCTION = 'introduction', 'Introduction'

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

    # Who is on it. Several agents is the normal case, not an exception, so
    # this is a many-to-many with no "primary agent" beside it — a second
    # field that is sometimes authoritative is a field every reader has to ask
    # about.
    #
    # Empty means nobody has been assigned yet, which is exactly the condition
    # RoutingStep fires on. A requester who picked agents themselves is never
    # re-routed.
    agents = models.ManyToManyField('agents.Agent', through='TaskAgent',
                                    related_name='assigned_work_items', blank=True)

    # Per-task instructions for the task manager, written by the requester
    # when they pick two or more agents ("Coordination notes" in the create
    # modal). Appended to the manager's prompt for this task and no other —
    # which is the whole point, and what agent groups got wrong by making one
    # set of instructions apply everywhere at once.
    coordination_notes = models.TextField(blank=True, default='')

    # The conversation about this ticket. Created with it, so a task always
    # has somewhere to be talked about — including before it has been routed,
    # which is exactly when a requester is most likely to say more.
    chat = models.OneToOneField('chats.Chat', on_delete=models.SET_NULL, null=True, blank=True, related_name='task')

    # Set right after creation from the row's own pk (TUN%03d) — piggybacks
    # on the DB's own auto-increment for uniqueness instead of a counter
    # table.
    ref = models.CharField(max_length=20, blank=True, default='')

    kind                = models.CharField(max_length=20, choices=Kind.choices, default=Kind.WORK)
    origin              = models.CharField(max_length=20, choices=Origin.choices, default=Origin.APP)
    source_channel      = models.ForeignKey('channels.ChannelConnection', on_delete=models.SET_NULL, null=True, blank=True, related_name='work_items')
    platform_channel_id = models.CharField(max_length=100, blank=True, default='', help_text='Platform-side channel id, e.g. a Slack channel id.')
    source_thread_key   = models.CharField(max_length=100, blank=True, default='', help_text='Platform-side thread id — same value for every mention in one thread, so only the first creates a task.')

    title    = models.CharField(max_length=300)
    raw_text = models.TextField(blank=True, default='')
    # Task Manager's expanded brief for whoever is assigned — what the
    # requester is asking and how to approach it. Canonical ask stays in
    # `raw_text`; this is the handoff the specialists read, not a rewrite
    # that replaces the user's words.
    brief = models.TextField(blank=True, default='')

    requester       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='requested_work_items')
    requester_email = models.CharField(max_length=254, blank=True, default='')

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_QUEUE)

    # Born from a routine run: which run and which Work step template made this
    # ticket. Null for board/Slack tickets that are not part of a chain.
    routine_run  = models.ForeignKey(
        'routines.RoutineRun', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='tasks',
    )
    routine_step = models.ForeignKey(
        'routines.RoutineStep', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='run_tasks',
    )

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
    def assigned_agents(self) -> list:
        """Everyone on this task, in the order they were put on it."""
        return [link.agent for link in
                self.task_agents.select_related('agent').order_by('order', 'pk')]

    @property
    def lead_agent(self):
        """The first agent, for the handful of places that genuinely need one
        — the Slack identity a reply is posted under, say. Not an authority:
        with several agents on a task every reply names its own speaker."""
        agents = self.assigned_agents
        return agents[0] if agents else None

    @property
    def is_routed(self) -> bool:
        return self.task_agents.exists()

    @property
    def assignee_label(self) -> str:
        """What the Tasks list and the Agents property show.

        One or two agents are named. Three or more keep the first two and a
        "+N" for the rest, so a long roster does not blow the column or the
        pane's property row. Empty is still two different states: "Routing…"
        while the task manager is deciding, "Unassigned" once it has settled
        with nobody (DECISIONS section 7).
        """
        agents = self.assigned_agents
        if not agents:
            return 'Unassigned' if self.is_settled else 'Routing…'
        if len(agents) == 1:
            return agents[0].name
        if len(agents) == 2:
            return f'{agents[0].name}, {agents[1].name}'
        return f'{agents[0].name}, {agents[1].name} +{len(agents) - 2}'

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


class TaskAttachment(BaseModel):
    """A file dropped onto the create-task modal.

    `task` is nullable and `draft_key` is how an upload survives that: the
    modal has no task to attach to until Create is pressed, so a file picked
    while typing is filed under the browser's own draft key first and the
    create view re-parents every attachment carrying that key onto the row it
    just made. What an agent later does with the file is deliberately not
    this model's concern.
    """
    org           = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='task_attachments')
    task          = models.ForeignKey(TunnelTask, on_delete=models.CASCADE, null=True, blank=True, related_name='attachments')
    draft_key     = models.CharField(max_length=40, blank=True, default='')
    file          = models.FileField(upload_to='task_attachments/%Y/%m/')
    original_name = models.CharField(max_length=255, blank=True, default='')
    size          = models.PositiveIntegerField(default=0)
    uploaded_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['draft_key'], name='attachment_draft_key_idx'),
        ]

    def __str__(self):
        return self.original_name or self.file.name


class TaskAgent(models.Model):
    """One agent on one task.

    Ordered, because the order the requester picked them in is the order the
    task manager is told about them, and a coordination note like "draft it
    first, then have legal check it" only makes sense against a stable list.
    """
    task       = models.ForeignKey(TunnelTask, on_delete=models.CASCADE, related_name='task_agents')
    agent      = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, related_name='task_assignments')
    order      = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'pk']
        unique_together = ('task', 'agent')

    def __str__(self):
        return f'{self.task.ref} → {self.agent.name}'


# Approvals live in their own module for readability but must be importable
# from here, which is where Django looks for this app's models.
from tasks.approvals import ApprovalRequest, ApprovalService  # noqa: E402,F401
from tasks.artifacts import TaskArtifact, ArtifactStore  # noqa: E402,F401
