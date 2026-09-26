from django.conf import settings
from django.db import models

from core.models import BaseModel


class Pipeline(BaseModel):
    """A designed graph of steps — what CrewAI's own Flow models.

    Not the platform's task lifecycle: that is `flows.runtime.TaskFlow`, which
    is re-entrant, event-driven and spans days. A Pipeline is the opposite
    shape on purpose — a self-contained run with branches, of the kind that
    belongs *inside* one lifecycle step rather than around it.

    It orchestrates agent groups one-directionally; a group has no awareness
    of the Pipeline that invoked it.
    """

    class Status(models.TextChoices):
        DRAFT    = 'draft',    'Draft'
        ACTIVE   = 'active',   'Active'
        ARCHIVED = 'archived', 'Archived'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='pipelines')
    team = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='pipelines')

    name        = models.CharField(max_length=200)
    slug        = models.SlugField(max_length=200)
    description = models.TextField(blank=True, default='')
    status      = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_pipelines')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name


class PipelineStep(BaseModel):
    """One @start/@listen/@router method. Trigger edges (which prior steps
    fire this one) live in PipelineStepTrigger, supporting CrewAI's
    or_()/and_() composite-trigger combinators via `trigger_combinator`."""

    class StepType(models.TextChoices):
        START  = 'start',  'Start'
        LISTEN = 'listen', 'Listen'
        ROUTER = 'router', 'Router'

    class Combinator(models.TextChoices):
        AND = 'and', 'All triggers (and_)'
        OR  = 'or',  'Any trigger (or_)'

    pipeline = models.ForeignKey(Pipeline, on_delete=models.CASCADE, related_name='steps')
    name = models.CharField(max_length=200)
    step_type = models.CharField(max_length=20, choices=StepType.choices, default=StepType.START)

    group = models.ForeignKey('agents.AgentGroup', on_delete=models.SET_NULL, null=True, blank=True, related_name='pipeline_steps',
                               help_text='Agent group this step kicks off, if any — a step can also just run plain logic.')

    triggered_by = models.ManyToManyField('self', through='PipelineStepTrigger', symmetrical=False,
                                           related_name='triggers_step', blank=True)
    trigger_combinator = models.CharField(max_length=10, choices=Combinator.choices, default=Combinator.OR,
                                           help_text='How multiple triggers combine — CrewAI\'s and_()/or_().')
    route_value = models.CharField(max_length=200, blank=True, default='',
                                    help_text="For a step listening to a router's branch, the specific value it listens for.")

    config = models.JSONField(default=dict, blank=True)
    order  = models.PositiveIntegerField(default=0, help_text='Layout hint only — actual sequencing comes from trigger edges.')

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.name} ({self.pipeline})"


class PipelineStepTrigger(models.Model):
    """Edge in the Pipeline graph — `step` fires after `trigger_step` completes."""
    step         = models.ForeignKey(PipelineStep, on_delete=models.CASCADE, related_name='trigger_edges')
    trigger_step = models.ForeignKey(PipelineStep, on_delete=models.CASCADE, related_name='triggered_edges')
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('step', 'trigger_step')

    def __str__(self):
        return f"{self.trigger_step} → {self.step}"
