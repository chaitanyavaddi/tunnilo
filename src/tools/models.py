from django.db import models
from django.conf import settings


class Tool(models.Model):
    """Maps to CrewAI's Tool concept — an executable capability an Agent can
    invoke. Org-scoped and shareable across every Agent/Task in the org,
    matching CrewAI's own many-to-many Tool↔Agent/Task cardinality."""

    class Kind(models.TextChoices):
        BUILTIN = 'builtin', 'Built-in'
        CUSTOM  = 'custom',  'Custom'
        API     = 'api',     'API call'
        MCP     = 'mcp',     'MCP server'

    org         = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='tools')
    name        = models.CharField(max_length=200)
    slug        = models.SlugField(max_length=200)
    description = models.TextField(help_text='What this tool does — this is what drives an agent\'s tool selection.')
    kind        = models.CharField(max_length=20, choices=Kind.choices, default=Kind.CUSTOM)
    config      = models.JSONField(default=dict, blank=True)
    cacheable   = models.BooleanField(default=True)
    result_as_answer = models.BooleanField(default=False)
    is_active   = models.BooleanField(default=True)
    created_by  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_tools')
    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name
