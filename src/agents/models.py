"""Who does the work, and what each of them is able to do.

An Agent is CrewAI's Agent: a role, a goal and an LLM. What it can be *asked*
is an Operation — one named job, written as instructions, with its own tools
and its own reading. An agent has no open-ended capabilities any more: if it
is not an operation, the agent does not do it.

There are no agent groups. A group coupled agents globally — editing one
silently changed every routine and task that used it, and it was a second
place to write instructions. Collaboration is task-specific instead: a task
names the agents it needs and carries its own coordination notes, and a
routine step names exactly one agent.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from core.models import BaseModel
from skills.models import Skill


def default_llm_model():
    """Read at save time, not import time, so changing DEFAULT_LLM_MODEL in
    settings/.env takes effect without a migration."""
    return getattr(settings, 'DEFAULT_LLM_MODEL', 'openai/gpt-4o')


class AgentFolder(models.Model):
    """A shelf one person puts their agents on — owner > folder > agent, one
    level deep. Purely organisational: a folder is where an agent is filed,
    never who it works with."""
    org        = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='agent_folders')
    team       = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='agent_folders')
    owner      = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='agent_folders')
    name       = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        unique_together = ('team', 'owner', 'name')

    def __str__(self):
        return f"{self.name} ({self.owner})"


class AgentQuerySet(models.QuerySet):
    def visible(self):
        """Excludes platform-owned agents (e.g. the task manager) from any
        user-facing list."""
        return self.filter(is_internal=False)

    def visible_to(self, user):
        """What one person is allowed to see: anything shared with the whole
        organization, anything on a team they are on, plus their own.

        The team clause is a subquery rather than a join so an agent on two of
        the user's teams cannot come back twice — a duplicated row in the
        sidebar is the kind of bug that only shows up for the people with the
        most teams.
        """
        from teams.models import TeamMember
        on_teams = TeamMember.objects.filter(user=user).values('team_id')
        return self.visible().filter(
            models.Q(visibility=Agent.Visibility.ORGANIZATION)
            | models.Q(visibility=Agent.Visibility.TEAM, team_id__in=on_teams)
            | models.Q(owner=user)
        )

    def assignable(self, org=None, team=None):
        """Agents actually eligible for new work. Drafts are included: an
        agent can be tested before it is published (DECISIONS section 5), and
        `live()` is what a Slack-facing list wants."""
        qs = self.visible().exclude(status=Agent.Status.ARCHIVED)
        if org is not None:
            qs = qs.filter(org=org)
        if team is not None:
            qs = qs.filter(team=team)
        return qs


class Agent(BaseModel):
    """Maps to CrewAI's Agent — an autonomous unit with a role/goal/backstory
    and an LLM, that Tasks can be assigned to and Crews can include."""

    class Status(models.TextChoices):
        # Two states and an archive. DECISIONS section 5: draft → live via
        # Publish, and Unpublish puts it back. There used to be an `inactive`
        # between them, which meant "published but switched off" — a state
        # nothing in the product could explain to its owner.
        DRAFT    = 'draft',    'Draft'
        LIVE     = 'live',     'Live'
        ARCHIVED = 'archived', 'Archived'

    class Visibility(models.TextChoices):
        PRIVATE      = 'private',      'Private'
        TEAM         = 'team',         'Team'
        ORGANIZATION = 'organization', 'Organization'

    class Approvals(models.TextChoices):
        """What this agent does by default when an operation has no approval
        of its own. A per-tool `approval` on OperationTool overrides it."""
        NEVER     = 'never',     'Never ask'
        SENSITIVE = 'sensitive', 'Ask for sensitive actions'
        ALWAYS    = 'always',    'Ask before every action'

    objects = AgentQuerySet.as_manager()

    org    = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='agents')
    team   = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='agents')
    owner  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='owned_agents')
    folder = models.ForeignKey(AgentFolder, on_delete=models.SET_NULL, null=True, blank=True, related_name='agents')

    name   = models.CharField(max_length=200)
    slug   = models.SlugField(max_length=200)
    # Opaque URL id. Names/slugs are guessable and rename; this is neither.
    # The agent page lives at /agents/<public_id>/.
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)

    # CrewAI Agent core. Plain text, all four: the Config pane's PROFILE
    # section is label-left / field-right rows with three-line textareas, not
    # a rich editor, so the `_html` twins these used to carry had nothing
    # writing them and nothing reading them.
    role      = models.CharField(max_length=200)
    goal      = models.TextField()
    backstory = models.TextField(blank=True, default='')

    llm_model       = models.CharField(max_length=100, default=default_llm_model)
    llm_temperature = models.FloatField(null=True, blank=True)
    llm_max_tokens  = models.IntegerField(null=True, blank=True)

    # Behavior config
    allow_delegation         = models.BooleanField(default=False)
    memory_enabled           = models.BooleanField(default=False)
    max_iter                 = models.IntegerField(default=25)
    max_rpm                  = models.IntegerField(null=True, blank=True)
    max_execution_time       = models.IntegerField(null=True, blank=True, help_text='Seconds')
    verbose                  = models.BooleanField(default=False)
    cache_enabled            = models.BooleanField(default=False)
    respect_context_window   = models.BooleanField(default=True)
    multimodal               = models.BooleanField(default=False)
    reasoning                = models.BooleanField(default=False)

    status      = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    visibility  = models.CharField(max_length=20, choices=Visibility.choices, default=Visibility.PRIVATE)
    approvals   = models.CharField(max_length=20, choices=Approvals.choices, default=Approvals.SENSITIVE)

    # Set the moment a live agent's config changes and cleared by publish() —
    # the fact the topbar needs to tell "published, and this is what's live"
    # apart from "published, but not what's live any more" (DECISIONS
    # revisited: explicit save state instead of a silent autosave nobody can
    # read the status of).
    needs_republish = models.BooleanField(default=False)
    is_favorite = models.BooleanField(default=False)

    # ── Where it answers ─────────────────────────────────────────────
    # Which channels it replies in is a ChannelSubscription row, not a column
    # here: DECISIONS section 12 wants Teams, WhatsApp and Telegram behind the
    # same interface later, and a `slack_channels` column would have to be
    # renamed or joined by a second one the moment that lands.
    #
    # These two are genuinely about the agent rather than about one channel,
    # so they stay.
    direct_messages       = models.BooleanField(default=True, help_text='Answers a direct message.')
    reply_without_mention = models.BooleanField(default=False, help_text='Replies in a subscribed channel without being tagged.')

    # Platform-owned (e.g. the triage manager that routes a new Task to the
    # right agent) — real Agent rows so they reuse the same LLM/tool config
    # and engine machinery, but excluded from every user-facing agent list.
    is_internal = models.BooleanField(default=False)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_agents')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name

    @property
    def is_live(self):
        """Published, and therefore answering in its Slack channels."""
        return self.status == Agent.Status.LIVE

    # Kept as an alias because the engine and the channel layer both ask this
    # question in CrewAI's vocabulary, not the product's.
    is_active = is_live

    @property
    def is_draft(self):
        return self.status == Agent.Status.DRAFT

    def publish(self):
        """Makes the agent available in its Slack channels. The test chat
        works either side of this."""
        self.status = Agent.Status.LIVE
        self.needs_republish = False
        self.save(update_fields=['status', 'needs_republish', 'updated_at'])

    def unpublish(self):
        self.status = Agent.Status.DRAFT
        self.needs_republish = False
        self.save(update_fields=['status', 'needs_republish', 'updated_at'])


class OperationQuerySet(models.QuerySet):
    def enabled(self):
        return self.filter(is_enabled=True)


class LibraryOperation(BaseModel):
    """An operation kept in a library so several agents can share it.

    What is shared is the job itself — its name, when to use it, its
    instructions and the knowledge it reads. Each agent that uses it holds a
    linked Operation (`Operation.library_operation`) that is overwritten from
    here on every save, so a fix made once reaches every agent. Tools are not
    shared: what a team may call is that team's integrations policy, so each
    linked operation keeps its own.

    Scoped like a knowledge source: the org's library (all teams or selected
    ones) or one team's. An agent may only link an operation its team can use.
    """

    class Level(models.TextChoices):
        ORG  = 'org',  'Org library'
        TEAM = 'team', 'Team library'

    class Availability(models.TextChoices):
        ALL      = 'all',      'All teams'
        SELECTED = 'selected', 'Selected teams'

    org          = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='library_operations')
    public_id    = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    name         = models.CharField(max_length=200)
    description  = models.CharField(max_length=500, blank=True, default='')
    markdown_body = models.TextField(blank=True, default='')

    level        = models.CharField(max_length=10, choices=Level.choices, default=Level.TEAM)
    team         = models.ForeignKey('teams.Team', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='library_operations')
    availability = models.CharField(max_length=10, choices=Availability.choices, default=Availability.ALL)
    teams        = models.ManyToManyField('teams.Team', blank=True, related_name='available_library_operations')
    folder       = models.ForeignKey('knowledge.LibraryFolder', on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name='operations')

    knowledge_sources = models.ManyToManyField('knowledge.KnowledgeSource', blank=True,
                                               related_name='library_operations')
    created_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                     related_name='+')

    class Meta:
        ordering = ['name']
        constraints = [
            models.CheckConstraint(
                name='libop_level_owner',
                condition=(models.Q(level='org', team__isnull=True)
                           | models.Q(level='team', team__isnull=False)),
            ),
        ]

    def __str__(self):
        return self.name


class Operation(BaseModel):
    """One named job an agent can be asked to do.

    A Blog Writer handles "short-form write-up" and "listicle"; each is an
    operation. The instructions live on `skill` — CrewAI's own SKILL.md, a
    procedural package injected verbatim into the prompt — and the tools and
    reading hang off the operation rather than off the agent, because what a
    listicle may reach is not what a case study may.

    Nothing an agent does is outside one of these. An agent with no operations
    has a role and a goal and no idea how to act on either.
    """

    objects = OperationQuerySet.as_manager()

    org   = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='operations')
    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='operations')

    name        = models.CharField(max_length=200)
    slug        = models.SlugField(max_length=200)
    # Opaque URL id. Sequential pks are guessable (`…/op/23844`); a UUID is
    # not. The editor lives at /agents/ops/<public_id>/ — agent comes from
    # the row, so it is not in the path either.
    public_id   = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, db_index=True)
    description = models.CharField(max_length=500, blank=True, default='',
                                   help_text='When should the agent use it? One line.')

    # The instruction package. One per operation, created with it and deleted
    # with it — the operation is what a person writes, the skill is what the
    # engine is handed.
    skill = models.OneToOneField('skills.Skill', on_delete=models.CASCADE, related_name='operation')

    tools             = models.ManyToManyField('tools.Tool', through='OperationTool', related_name='operations', blank=True)
    knowledge_sources = models.ManyToManyField('knowledge.KnowledgeSource', through='OperationKnowledge', related_name='operations', blank=True)

    is_enabled = models.BooleanField(default=True)
    order      = models.PositiveIntegerField(default=0)

    # Set when this operation is a linked copy of a library operation: its
    # name, description, instructions and knowledge are then kept in step
    # from there and are not edited here. Detaching clears it and keeps the
    # content as this agent's own.
    library_operation = models.ForeignKey(LibraryOperation, on_delete=models.SET_NULL, null=True,
                                          blank=True, related_name='linked')

    # Roughly how long this job takes a person, in minutes. Set by the owner,
    # and the only input to the Home brief's "saved you about X" clause.
    #
    # Null on purpose, and null is not zero: DECISIONS section 10 says to hide
    # the time clause entirely until somebody has set this, rather than invent
    # a number. A made-up saving is worse than no saving — it is the one
    # figure a sceptical reader will check.
    typical_manual_minutes = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['order', 'name']
        unique_together = ('agent', 'slug')
        indexes = [
            models.Index(fields=['agent', 'is_enabled'], name='operation_agent_on_idx'),
        ]

    def __str__(self):
        return f'{self.agent.name} · {self.name}'

    @property
    def ref(self) -> str:
        """Stable, unguessable URL id for the editor."""
        return str(self.public_id)

    @property
    def instructions(self) -> str:
        """What a prompt is given — always the markdown, never the HTML."""
        return self.skill.markdown_body


@receiver(post_delete, sender=Operation)
def _delete_orphaned_skill(sender, instance, **kwargs):
    """An operation's skill goes with it, however the operation went.

    OperationService.delete did this itself, which covered the one path a
    person clicks. It did not cover the others: deleting an AGENT cascades to
    its operations without touching the service, and the skills were left
    behind. Because a skill's slug is derived from the agent's, re-creating an
    agent with the same name then failed outright on a unique constraint —
    "add operation" 500'd on a fresh agent, which is as early as a bug can bite.
    """
    if instance.skill_id:
        Skill.objects.filter(pk=instance.skill_id).delete()


class OperationTool(models.Model):
    """A tool, as one operation is allowed to use it.

    Run as and Approval live here rather than on the Tool because they are
    properties of the job, not of the capability: the same "post to Slack"
    tool needs nobody's permission to post a draft into a scratch channel and
    needs the owner's to post a customer announcement.
    """

    class RunAs(models.TextChoices):
        # The default, and the safer one: the tool acts with the access of
        # whoever asked, so an agent can never reach further than the person
        # it is answering.
        REQUESTER = 'requester', 'Requester, using their access'
        AGENT     = 'agent',     'Agent'

    class Approval(models.TextChoices):
        NONE   = 'none',   'Not needed'
        OWNER  = 'owner',  'Ask owner'
        PERSON = 'person', 'Ask a named person'

    operation  = models.ForeignKey(Operation, on_delete=models.CASCADE, related_name='operation_tools')
    tool       = models.ForeignKey('tools.Tool', on_delete=models.CASCADE, related_name='tool_operations')

    is_enabled = models.BooleanField(default=True)
    # For Composio toolkit stubs: permission grain is the *app*.
    # null = whole app (runtime search discovers current actions).
    # A list = optional pins (preload those slugs; search still available).
    action_slugs = models.JSONField(null=True, blank=True)
    run_as     = models.CharField(max_length=20, choices=RunAs.choices, default=RunAs.REQUESTER)
    approval   = models.CharField(max_length=20, choices=Approval.choices, default=Approval.NONE)
    # Only read when approval is PERSON. Nullable rather than validated at the
    # model layer because an owner half-way through configuring a tool should
    # not be blocked from saving the rest of it — the Checks card tells them
    # (advisorily, DECISIONS section 6) that it is not finished.
    approver   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='tool_approvals')

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('operation', 'tool')

    def __str__(self):
        return f'{self.operation} ↔ {self.tool}'

    @property
    def needs_approval(self) -> bool:
        return self.approval != OperationTool.Approval.NONE


class OperationKnowledge(models.Model):
    operation  = models.ForeignKey(Operation, on_delete=models.CASCADE, related_name='operation_knowledge_links')
    source     = models.ForeignKey('knowledge.KnowledgeSource', on_delete=models.CASCADE, related_name='source_operations')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('operation', 'source')

    def __str__(self):
        return f'{self.operation} ↔ {self.source}'


# The keep-current loop's model lives in its own module for readability but
# must be importable from here, which is where Django looks. Hidden behind
# FEATURES['keep_current_loop'] — see agents.suggestions.
from agents.suggestions import SuggestedUpdate, SuggestionService  # noqa: E402,F401
