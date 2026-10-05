from django.db import models
from django.conf import settings
from core.models import BaseModel


class LibraryFolder(models.Model):
    """A shelf in a library, for people to organise what is in it.

    Purely organisational, the same promise an agent folder makes: a folder is
    where something is filed, never who can use it. Access stays with each
    item's own scope. A folder belongs to one library — the org's (`team` is
    null) or one team's — and only holds items from that library, so filing
    something can never quietly change its audience.

    `kind` lets the operations library use the same shelves.
    """

    class Kind(models.TextChoices):
        KNOWLEDGE = 'knowledge', 'Knowledge'
        OPERATION = 'operation', 'Operations'

    org        = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='library_folders')
    team       = models.ForeignKey('teams.Team', on_delete=models.CASCADE, null=True, blank=True,
                                   related_name='library_folders')
    kind       = models.CharField(max_length=10, choices=Kind.choices, default=Kind.KNOWLEDGE)
    name       = models.CharField(max_length=120)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        indexes = [models.Index(fields=['org', 'team', 'kind'], name='libfolder_lib_idx')]

    def __str__(self):
        return self.name


class KnowledgeSource(BaseModel):
    """One source of knowledge in a library: a file, a web page, a set of a
    website's pages, a YouTube video, or text someone pasted.

    Every kind ends the same way — as markdown (`extracted_text`, mirrored to
    R2 at `markdown_key`) that agents list, read and search through their
    knowledge tools. Nothing is put in a prompt up front.

    Distinct from an operation's instructions (injected verbatim) and from a
    Tool (a callable action). Attached per operation, never to an agent as a
    whole: what a listicle needs to read is not what a case study does."""

    class Kind(models.TextChoices):
        TEXT    = 'text',    'Text'
        FILE    = 'file',    'File'
        PAGE    = 'page',    'Web page'
        WEBSITE = 'website', 'Website'
        YOUTUBE = 'youtube', 'YouTube'

    class Status(models.TextChoices):
        # DRAFT rows sit in someone's Add knowledge dialog and are invisible
        # everywhere else until they press Add.
        DRAFT      = 'draft',      'Draft'
        QUEUED     = 'queued',     'Queued'
        PROCESSING = 'processing', 'Processing'
        READY      = 'ready',      'Ready'
        FAILED     = 'failed',     'Failed'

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
        # read again (knowledge.tasks.refresh_due).
        MANUAL = 'manual', 'Only when asked'
        DAILY  = 'daily',  'Daily'
        WEEKLY = 'weekly', 'Weekly'

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='knowledge_sources')
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.TEXT)

    content   = models.TextField(blank=True, default='', help_text='What was pasted, for a text source.')
    url       = models.URLField(max_length=2000, blank=True, default='')
    # A website is the pages someone picked from its map, not a blind crawl.
    page_urls = models.JSONField(default=list, blank=True)

    # Scope. Existing rows default to an org file every team can use, which is
    # how they behaved before scope existed.
    level        = models.CharField(max_length=10, choices=Level.choices, default=Level.ORG)
    team         = models.ForeignKey('teams.Team', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='library_files')
    agent        = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, null=True, blank=True,
                                     related_name='private_knowledge')
    availability = models.CharField(max_length=10, choices=Availability.choices, default=Availability.ALL)
    teams        = models.ManyToManyField('teams.Team', blank=True, related_name='available_knowledge')

    # The uploaded original, in the private R2 bucket.
    storage_key   = models.CharField(max_length=500, blank=True, default='')
    original_name = models.CharField(max_length=255, blank=True, default='')
    content_type  = models.CharField(max_length=100, blank=True, default='')
    size          = models.PositiveIntegerField(default=0)

    # What an agent reads, and its copy in R2.
    extracted_text = models.TextField(blank=True, default='')
    markdown_key   = models.CharField(max_length=500, blank=True, default='')

    status       = models.CharField(max_length=12, choices=Status.choices, default=Status.READY)
    progress     = models.CharField(max_length=200, blank=True, default='')
    error        = models.CharField(max_length=500, blank=True, default='')
    processed_at = models.DateTimeField(null=True, blank=True)
    refresh      = models.CharField(max_length=10, choices=Refresh.choices, default=Refresh.MANUAL)

    # What reading it cost, for per-org usage. Totals across refreshes.
    provider     = models.CharField(max_length=20, blank=True, default='')
    credits_used = models.PositiveIntegerField(default=0)

    folder = models.ForeignKey(LibraryFolder, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='sources')

    # Which Add knowledge dialog a draft belongs to ("library", "op:<uuid>").
    draft_context = models.CharField(max_length=80, blank=True, default='')

    is_active  = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_knowledge_sources')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')
        indexes = [models.Index(fields=['org', 'status'], name='knowledge_org_status_idx')]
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

    @property
    def busy(self) -> bool:
        return self.status in (self.Status.QUEUED, self.Status.PROCESSING)

    @property
    def type_label(self) -> str:
        """"PDF", "Excel", "Web page"… — the file's own type for a file."""
        if self.kind == self.Kind.FILE:
            from knowledge.engine import label_of
            return label_of(self.original_name)
        return self.get_kind_display()
