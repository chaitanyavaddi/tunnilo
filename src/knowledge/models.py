from django.db import models
from django.conf import settings
from core.models import BaseModel


class KnowledgeSource(BaseModel):
    """A file in the Library — CrewAI's Knowledge, a reference document
    embedded into a vector store and retrieved by semantic search, giving an
    agent recall without occupying prompt space until needed.

    Distinct from an operation's instructions (injected verbatim) and from a
    Tool (a callable action). Attached per operation, never to an agent as a
    whole: what a listicle needs to read is not what a case study does."""

    class SourceType(models.TextChoices):
        STRING    = 'string',    'Inline text'
        TEXT_FILE = 'text_file', 'Text file'
        PDF       = 'pdf',       'PDF'
        CSV       = 'csv',       'CSV'
        EXCEL     = 'excel',     'Excel'
        JSON      = 'json',      'JSON'
        URL       = 'url',       'URL'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='knowledge_sources')
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200)

    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.STRING)
    content     = models.TextField(blank=True, default='', help_text='Inline text — used when source_type is "string".')
    file_url    = models.URLField(blank=True, default='', help_text='Used when source_type is a file/URL type.')

    embedder_provider = models.CharField(max_length=50, default='openai')
    embedder_config   = models.JSONField(default=dict, blank=True)
    collection_name   = models.CharField(max_length=200, blank=True, default='')

    is_active  = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_knowledge_sources')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return self.name
