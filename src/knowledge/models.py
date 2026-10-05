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

    class Level(models.TextChoices):
        # Where the file lives and who manages it. Who may *use* it follows
        # from this (see knowledge.access) — never from the storage path.
        ORG   = 'org',   'Org library'
        TEAM  = 'team',  'Team library'
        AGENT = 'agent', 'This agent only'

    class Availability(models.TextChoices):
        # Org-level files only, and the same two answers an Integration gives.
        ALL      = 'all',      'All teams'
        SELECTED = 'selected', 'Selected teams'

    class Refresh(models.TextChoices):
        # Web sources only. A saved copy goes stale; this is how often it is
        # fetched again (knowledge.tasks.refresh_due).
        MANUAL = 'manual', 'Only when asked'
        DAILY  = 'daily',  'Daily'
        WEEKLY = 'weekly', 'Weekly'

    class Fetch(models.TextChoices):
        NONE    = '',        'Not a web source'
        PENDING = 'pending', 'Fetching'
        READY   = 'ready',   'Ready'
        FAILED  = 'failed',  'Failed'

    class SourceType(models.TextChoices):
        STRING    = 'string',    'Inline text'
        TEXT_FILE = 'text_file', 'Text file'
        PDF       = 'pdf',       'PDF'
        DOCX      = 'docx',      'Word'
        CSV       = 'csv',       'CSV'
        EXCEL     = 'excel',     'Excel'
        JSON      = 'json',      'JSON'
        URL       = 'url',       'Web page'
        WEBSITE   = 'website',   'Website'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='knowledge_sources')
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200)

    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.STRING)
    content     = models.TextField(blank=True, default='', help_text='Inline text — used when source_type is "string".')
    file_url    = models.URLField(max_length=2000, blank=True, default='', help_text='Used when source_type is a file/URL type.')

    embedder_provider = models.CharField(max_length=50, default='openai')
    embedder_config   = models.JSONField(default=dict, blank=True)
    collection_name   = models.CharField(max_length=200, blank=True, default='')

    # Scope. Existing rows default to an org file every team can use, which is
    # how they behaved before scope existed.
    level        = models.CharField(max_length=10, choices=Level.choices, default=Level.ORG)
    team         = models.ForeignKey('teams.Team', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='library_files')
    agent        = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='private_knowledge')
    availability = models.CharField(max_length=10, choices=Availability.choices, default=Availability.ALL)
    teams        = models.ManyToManyField('teams.Team', blank=True, related_name='available_knowledge')

    # The uploaded file, in the private R2 bucket. Empty for inline text and
    # for older URL-backed rows (`file_url`).
    storage_key    = models.CharField(max_length=500, blank=True, default='')
    original_name  = models.CharField(max_length=255, blank=True, default='')
    content_type   = models.CharField(max_length=100, blank=True, default='')
    size           = models.PositiveIntegerField(default=0)
    # What an agent actually reads: text pulled out of the file at upload.
    extracted_text = models.TextField(blank=True, default='')

    # Web sources: `file_url` is the link. A whole site is crawled up to
    # `max_pages`; a page or a linked document is fetched once per refresh.
    max_pages    = models.PositiveSmallIntegerField(default=0)
    refresh      = models.CharField(max_length=10, choices=Refresh.choices, default=Refresh.MANUAL)
    fetch_status = models.CharField(max_length=10, choices=Fetch.choices, default=Fetch.NONE, blank=True)
    fetch_error  = models.CharField(max_length=500, blank=True, default='')
    fetched_at   = models.DateTimeField(null=True, blank=True)

    is_active  = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_knowledge_sources')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')
        constraints = [
            # Each level names exactly the owner it needs and no other, so a
            # row can never be half team file, half agent file.
            models.CheckConstraint(
                name='knowledge_level_owner',
                condition=(
                    models.Q(level='org', team__isnull=True, agent__isnull=True)
                    | models.Q(level='team', team__isnull=False, agent__isnull=True)
                    | models.Q(level='agent', agent__isnull=False, team__isnull=True)
                ),
            ),
        ]

    def __str__(self):
        return self.name
