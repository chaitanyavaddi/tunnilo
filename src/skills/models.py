from django.db import models
from django.conf import settings

from core.models import BaseModel


class SkillQuerySet(models.QuerySet):
    def visible(self):
        """Excludes platform-owned playbooks from every user-facing list."""
        return self.filter(is_internal=False)

    def published(self):
        """What an agent is actually taught.

        A draft is a skill somebody is halfway through writing, and half an
        instruction is worse than none: the agent follows it anyway.
        """
        return self.filter(status=Skill.Status.PUBLISHED)


class Skill(BaseModel):
    """CrewAI's Skill — a SKILL.md instruction package whose markdown body is
    injected VERBATIM into the agent's prompt when activated.

    Never reached on its own any more. A skill is the body of exactly one
    agents.Operation, created with it and deleted with it, because an
    instruction with nothing to say when it applies is an instruction nobody
    can act on. The tools and knowledge it references live on the operation —
    what an instruction may *reach* is a property of the job, not of the prose.
    """

    class Status(models.TextChoices):
        DRAFT     = 'draft',     'Draft'
        PUBLISHED = 'published', 'Published'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='skills')
    name = models.CharField(max_length=64, help_text="Lowercase alphanumeric + hyphens, matching CrewAI's SKILL.md name field.")
    slug = models.SlugField(max_length=200)
    description   = models.TextField(max_length=1024, blank=True, default='')
    markdown_body = models.TextField(blank=True, default='', help_text="The SKILL.md body — injected verbatim into the agent's prompt.")
    # What the editor wrote, and what it reads back. `markdown_body` is
    # derived from this on every save (core.html_text) and stays the one thing
    # a prompt ever sees: an <img src> is a file path to a model, which is
    # worse than silence because it reads as information.
    body_html = models.TextField(blank=True, default='')

    license       = models.CharField(max_length=100, blank=True, default='')
    compatibility = models.CharField(max_length=500, blank=True, default='', help_text='e.g. "crewai>=0.1.0"')
    metadata      = models.JSONField(default=dict, blank=True)
    version       = models.CharField(max_length=50, blank=True, default='')

    # Draft until somebody says otherwise. Autosave writes constantly, so a
    # skill is being written far more often than it is finished, and an agent
    # taught half an instruction follows it.
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    # Platform-owned playbooks (the Task Manager's routing skill, a team
    # manager's roster skill). Real rows so they reuse the same injection
    # machinery, never listed in a user-facing picker, editable in admin only.
    is_internal = models.BooleanField(default=False)
    created_by  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_skills')

    objects = SkillQuerySet.as_manager()

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name

    @property
    def is_published(self):
        return self.status == Skill.Status.PUBLISHED
