"""Who does the work, and what each of them is able to do.

An Agent is CrewAI's Agent: a role, a goal and an LLM. What it can be *asked*
is an Operation — one named job, written as instructions, with its own tools
and its own reading. An agent has no open-ended capabilities any more: if it
is not an operation, the agent does not do it.

An AgentGroup is a roster and nothing else — a name, a goal, and the agents on
it. It has no conversation of its own; a conversation belongs to a task.
"""
from django.db import models
from django.conf import settings

from core.models import BaseModel


def default_llm_model():
    """Read at save time, not import time, so changing DEFAULT_LLM_MODEL in
    settings/.env takes effect without a migration."""
    return getattr(settings, 'DEFAULT_LLM_MODEL', 'openai/gpt-4o')


class AgentFolder(models.Model):
    """A shelf one person puts their agents on — owner > folder > agent, one
    level deep. Purely organisational, and nothing to do with AgentGroup."""
    org        = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='agent_folders')
    team       = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='agent_folders')
    owner      = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='agent_folders')
    name       = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        unique_together = ('owner', 'name')

    def __str__(self):
        return f"{self.name} ({self.owner})"


class AgentQuerySet(models.QuerySet):
    def visible(self):
        """Excludes platform-owned agents (e.g. the task manager) from any
        user-facing list."""
        return self.filter(is_internal=False)

    def visible_to(self, user):
        """What one person is allowed to see: every public agent, plus their
        own private ones."""
        return self.visible().filter(
            models.Q(visibility=Agent.Visibility.PUBLIC) | models.Q(owner=user)
        )

    def assignable(self, org=None, team=None):
        """Visible agents actually eligible for new work."""
        qs = self.visible().exclude(status__in=[Agent.Status.ARCHIVED, Agent.Status.INACTIVE])
        if org is not None:
            qs = qs.filter(org=org)
        if team is not None:
            qs = qs.filter(team=team)
        return qs


class Agent(BaseModel):
    """Maps to CrewAI's Agent — an autonomous unit with a role/goal/backstory
    and an LLM, that Tasks can be assigned to and Crews can include."""

    class Status(models.TextChoices):
        DRAFT    = 'draft',    'Draft'
        ACTIVE   = 'active',   'Active'
        INACTIVE = 'inactive', 'Inactive'
        ARCHIVED = 'archived', 'Archived'

    class Visibility(models.TextChoices):
        PUBLIC  = 'public',  'Public'
        PRIVATE = 'private', 'Private'

    objects = AgentQuerySet.as_manager()

    org    = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='agents')
    team   = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='agents')
    owner  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='owned_agents')
    folder = models.ForeignKey(AgentFolder, on_delete=models.SET_NULL, null=True, blank=True, related_name='agents')

    name   = models.CharField(max_length=200)
    slug   = models.SlugField(max_length=200)
    avatar = models.URLField(blank=True)

    # CrewAI Agent core. `goal` and `backstory` are what a prompt is actually
    # given; the `_html` pair beside them is what the Identity editor wrote and
    # reads back. The plain form is derived from the HTML on every save (see
    # AgentService.autosave_identity) and is never edited directly, so the two
    # cannot drift into the agent reading something nobody wrote.
    role           = models.CharField(max_length=200)
    goal           = models.TextField()
    goal_html      = models.TextField(blank=True, default='')
    backstory      = models.TextField(blank=True, default='')
    backstory_html = models.TextField(blank=True, default='')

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
    is_favorite = models.BooleanField(default=False)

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
    def is_active(self):
        return self.status == Agent.Status.ACTIVE

    @property
    def is_public(self):
        return self.visibility == Agent.Visibility.PUBLIC

    def activate(self):
        self.status = Agent.Status.ACTIVE
        self.save(update_fields=['status', 'updated_at'])

    def deactivate(self):
        self.status = Agent.Status.INACTIVE
        self.save(update_fields=['status', 'updated_at'])

    def publish(self):
        self.status = Agent.Status.ACTIVE
        self.save(update_fields=['status', 'updated_at'])

    def unpublish(self):
        self.status = Agent.Status.DRAFT
        self.save(update_fields=['status', 'updated_at'])


class OperationQuerySet(models.QuerySet):
    def enabled(self):
        return self.filter(is_enabled=True)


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

    class Meta:
        ordering = ['order', 'name']
        unique_together = ('agent', 'slug')
        indexes = [
            models.Index(fields=['agent', 'is_enabled'], name='operation_agent_on_idx'),
        ]

    def __str__(self):
        return f'{self.agent.name} · {self.name}'

    @property
    def instructions(self) -> str:
        """What a prompt is given — always the markdown, never the HTML."""
        return self.skill.markdown_body


class OperationTool(models.Model):
    operation  = models.ForeignKey(Operation, on_delete=models.CASCADE, related_name='operation_tools')
    tool       = models.ForeignKey('tools.Tool', on_delete=models.CASCADE, related_name='tool_operations')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('operation', 'tool')

    def __str__(self):
        return f'{self.operation} ↔ {self.tool}'


class OperationKnowledge(models.Model):
    operation  = models.ForeignKey(Operation, on_delete=models.CASCADE, related_name='operation_knowledge_links')
    source     = models.ForeignKey('knowledge.KnowledgeSource', on_delete=models.CASCADE, related_name='source_operations')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('operation', 'source')

    def __str__(self):
        return f'{self.operation} ↔ {self.source}'


class AgentGroupQuerySet(models.QuerySet):
    def visible(self):
        return self.filter(is_internal=False)


class AgentGroup(BaseModel):
    """A roster: a name, what the roster is for, and who is on it.

    Not a conversation. A group used to carry a channel, a process, a manager
    and its own skills; every one of those was a second place to configure
    something the agents already carry, and the channel was a second place to
    talk about work a task already owns. What is left is the only thing a
    group was ever needed for — saying "these agents, together, for this" so a
    task can be handed to all of them at once.
    """

    objects = AgentGroupQuerySet.as_manager()

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='agent_groups')
    team = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='agent_groups')

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200)
    goal = models.TextField(blank=True, default='', help_text='What this group exists to achieve.')

    agents = models.ManyToManyField(Agent, through='AgentGroupAgent', related_name='groups', blank=True)

    # Platform-owned rosters (the requester's routing crew, the introductions
    # panel) — real rows so they run on the same machinery, hidden from every
    # user-facing list.
    is_internal = models.BooleanField(default=False)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='created_agent_groups')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name

    @property
    def handle(self):
        """How a routing decision names it."""
        return f'#{self.slug}'


class AgentGroupAgent(models.Model):
    group = models.ForeignKey(AgentGroup, on_delete=models.CASCADE, related_name='group_agents')
    agent = models.ForeignKey(Agent, on_delete=models.CASCADE, related_name='group_memberships')
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order']
        unique_together = ('group', 'agent')

    def __str__(self):
        return f'{self.group} ← {self.agent}'
