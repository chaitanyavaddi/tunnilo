from django.db import models
from django.conf import settings


class Tool(models.Model):
    """Maps to CrewAI's Tool concept — an executable capability an Agent can
    invoke. Org-scoped and shareable across every Agent/Task in the org,
    matching CrewAI's own many-to-many Tool↔Agent/Task cardinality."""

    class Kind(models.TextChoices):
        BUILTIN  = 'builtin',  'Built-in'
        CUSTOM   = 'custom',   'Custom'
        API      = 'api',      'API call'
        MCP      = 'mcp',      'MCP server'
        COMPOSIO = 'composio', 'Composio'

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


class Approval(models.IntegerChoices):
    """Who has to say yes before a tool runs.

    Integer-valued on purpose: the whole permission model rests on "the
    strictest layer wins", and with an ordinal ladder that is `max()` rather
    than a table of special cases. A named approver rides on top of a level as
    a separate FK — "Priya" is not stricter or looser than "Dana", it is the
    same rung with a name on it.
    """
    NONE        = 0, 'No approval'
    TEAM_MEMBER = 1, 'Team member'
    TEAM_ADMIN  = 2, 'Team admin'
    ORG_ADMIN   = 3, 'Org admin'


class Risk(models.TextChoices):
    READ         = 'read',         'Read'
    WRITE        = 'write',        'Write'
    EXTERNAL     = 'external',     'External'
    IRREVERSIBLE = 'irreversible', 'Irreversible'


# Catalogue sync defaults: apps-first means new actions are open until an
# org admin marks them sensitive (IntegrationActionPolicy). Risk is still
# stored on IntegrationTool for display; it no longer auto-raises approval.
DEFAULT_APPROVAL = {
    Risk.READ:         Approval.NONE,
    Risk.WRITE:        Approval.NONE,
    Risk.EXTERNAL:     Approval.NONE,
    Risk.IRREVERSIBLE: Approval.NONE,
}


class Integration(models.Model):
    """One Composio toolkit an org has enabled — Gmail, Slack, Notion.

    Enable ≠ connect. A row appears when an org *enables* the toolkit (pulls
    its tools and hangs policy on them). Connecting an account is a separate
    OAuth step.

    Personal and shared are parallel connection options, not an XOR:
    - Each can be on or off (`personal_enabled`, `shared_enabled`); the org
      admin picks one or both per app.
    - Each option has its own tool policy rows (IntegrationTool.lane).
    """

    class Mode(models.TextChoices):
        # Legacy field. New code uses personal_enabled / shared_enabled.
        SHARED   = 'shared',   'Shared account'
        PERSONAL = 'personal', 'Personal accounts'

    class Status(models.TextChoices):
        ENABLED   = 'enabled',   'Enabled'
        CONNECTED = 'connected', 'Connected'
        RECONNECT = 'reconnect', 'Needs reconnecting'
        PENDING   = 'pending',   'Enabled'  # legacy alias of ENABLED

    class Availability(models.TextChoices):
        ALL      = 'all',      'All teams'
        SELECTED = 'selected', 'Selected teams'

    org          = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='integrations')
    toolkit_slug = models.CharField(max_length=100)
    name         = models.CharField(max_length=200)
    logo         = models.URLField(blank=True, default='')
    description  = models.TextField(blank=True, default='')
    category     = models.CharField(max_length=100, blank=True, default='')
    version      = models.CharField(max_length=40, blank=True, default='')
    tools_count  = models.PositiveIntegerField(default=0)

    mode         = models.CharField(max_length=10, choices=Mode.choices, default=Mode.PERSONAL)
    # Which connection options are on. Admin may pick one or both.
    personal_enabled = models.BooleanField(default=True)
    shared_enabled = models.BooleanField(default=False)
    status       = models.CharField(max_length=10, choices=Status.choices, default=Status.ENABLED)
    availability = models.CharField(max_length=10, choices=Availability.choices, default=Availability.ALL)
    teams        = models.ManyToManyField('teams.Team', blank=True, related_name='available_integrations')

    # Shared-lane OAuth (org inbox). Personal uses PersonalConnection rows.
    connected_account_id = models.CharField(max_length=100, blank=True, default='')
    connected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='connected_integrations')
    connected_at = models.DateTimeField(null=True, blank=True)
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'toolkit_slug')

    def __str__(self):
        return f'{self.org} · {self.name}'

    @property
    def initial(self):
        return (self.name or self.toolkit_slug or '?')[0].upper()

    def available_to_label(self):
        if self.availability == self.Availability.ALL:
            return 'All teams'
        names = [team.name for team in self.teams.all()]
        return ', '.join(names) if names else 'No teams'

    @property
    def shared_connected(self):
        return bool(self.shared_enabled and self.connected_account_id)

    @property
    def connection_summary(self):
        """Subtitle for lists — which connection options are on."""
        parts = []
        if self.personal_enabled:
            parts.append('Personal')
        if self.shared_enabled:
            parts.append('Shared')
        return ' · '.join(parts) if parts else 'No connections'


class IntegrationTool(models.Model):
    """One action inside an enabled integration, for one connection lane.

    Personal and shared lanes each carry their own enable/approval policy so
    an org inbox can be stricter (or looser) than personal accounts.
    """

    class Lane(models.TextChoices):
        PERSONAL = 'personal', 'Personal'
        SHARED   = 'shared',   'Shared'

    integration = models.ForeignKey(Integration, on_delete=models.CASCADE, related_name='tools')
    lane        = models.CharField(max_length=10, choices=Lane.choices, default=Lane.PERSONAL)
    slug        = models.CharField(max_length=200)
    name        = models.CharField(max_length=200)
    description = models.TextField(blank=True, default='')
    risk        = models.CharField(max_length=20, choices=Risk.choices, default=Risk.WRITE)
    # Legacy per-row floor; apps-first policy lives on IntegrationActionPolicy.
    # Sync writes Approval.NONE; resolve() prefers the sparse exception list.
    approval    = models.IntegerField(choices=Approval.choices, default=Approval.NONE)
    approver    = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    is_enabled  = models.BooleanField(default=True)
    position    = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'name']
        unique_together = ('integration', 'lane', 'slug')

    def __str__(self):
        return self.slug

    @property
    def label(self):
        """'Send an email · Gmail' — a tool always travels with its source, so
        the way back to Integrations stays obvious from anywhere it appears."""
        return f'{self.name} · {self.integration.name}'


class TeamIntegrationTool(models.Model):
    """A team's narrowing of one org-level tool.

    A missing row means "inherit": on, at the org's approval level. The row
    exists only once a team admin has actually changed something, so the org
    raising a default reaches every team that never disagreed.
    """
    team     = models.ForeignKey('teams.Team', on_delete=models.CASCADE, related_name='tool_policies')
    tool     = models.ForeignKey(IntegrationTool, on_delete=models.CASCADE, related_name='team_policies')
    is_enabled = models.BooleanField(default=True)
    approval = models.IntegerField(choices=Approval.choices, null=True, blank=True)
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('team', 'tool')

    def __str__(self):
        return f'{self.team} · {self.tool.slug}'


class IntegrationActionPolicy(models.Model):
    """Sparse org exception: this action needs approval before use.

    Catalogue rows (IntegrationTool) are a UI cache of Composio's toolkit.
    Policy lives here so enabling an app does not create 32 Team-member
    ACL rows. New Composio actions stay open until an admin adds one.
    """
    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name='action_policies')
    action_slug = models.CharField(max_length=200)
    # Friendly name at the time of pinning — kept when the catalogue drifts.
    action_name = models.CharField(max_length=200, blank=True, default='')
    approval    = models.IntegerField(choices=Approval.choices, default=Approval.TEAM_MEMBER)
    approver    = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='+')
    # True when sync no longer sees this slug in Composio's catalogue.
    orphaned    = models.BooleanField(default=False)
    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['action_name', 'action_slug']
        unique_together = ('integration', 'action_slug')
        verbose_name_plural = 'integration action policies'

    def __str__(self):
        return f'{self.integration.toolkit_slug}:{self.action_slug}'

    @property
    def approval_label(self):
        return Approval(self.approval).label


class PersonalConnection(models.Model):
    """One person's own account for a personal-mode integration.

    Needed because "Run as requester" means the agent acts with the requester's
    own access, which only exists if they have connected. Without this row the
    agent has to ask them to first.
    """
    integration  = models.ForeignKey(Integration, on_delete=models.CASCADE, related_name='personal_connections')
    user         = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tool_connections')
    connected_account_id = models.CharField(max_length=100, blank=True, default='')
    connected_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('integration', 'user')

    def __str__(self):
        return f'{self.user} · {self.integration.name}'


class AccessRequest(models.Model):
    """Someone asking for an app or a tool they cannot reach.

    Deliberately not an ApprovalRequest (tasks.approvals): that one decides a
    tool call that an agent is holding mid-run, and belongs inline in the
    conversation where the context is (DECISIONS section 9). This one has no
    conversation — it is "Karan asked for GitHub in Engineering" — so it needs
    a queue, which is the org's Approvals page.
    """

    class Status(models.TextChoices):
        PENDING  = 'pending',  'Pending'
        APPROVED = 'approved', 'Approved'
        DECLINED = 'declined', 'Declined'

    org          = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='access_requests')
    team         = models.ForeignKey('teams.Team', on_delete=models.CASCADE, null=True, blank=True, related_name='access_requests')
    toolkit_slug = models.CharField(max_length=100, blank=True, default='')
    integration  = models.ForeignKey(Integration, on_delete=models.CASCADE, null=True, blank=True, related_name='requests')
    tool         = models.ForeignKey(IntegrationTool, on_delete=models.CASCADE, null=True, blank=True, related_name='requests')
    note         = models.CharField(max_length=500, blank=True, default='')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='access_requests')
    status       = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    decided_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='decided_access_requests')
    decided_at   = models.DateTimeField(null=True, blank=True)
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.requested_by} → {self.tool or self.integration or self.toolkit_slug}'


class ComposioConnection(models.Model):
    """One org's authorization for one Composio toolkit.

    Composio's own session model is per `user_id` — ours is the org, not a
    Django user, because "connect Gmail" here means the org's own Gmail for
    its agents to use, the same account every operation's tool card shares,
    not a private connection each person would have to make again.
    """
    org                  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='composio_connections')
    toolkit_slug         = models.CharField(max_length=50)
    connected_account_id = models.CharField(max_length=100, blank=True, default='')
    is_active            = models.BooleanField(default=False)
    connected_at         = models.DateTimeField(null=True, blank=True)
    created_at           = models.DateTimeField(auto_now_add=True)
    updated_at           = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('org', 'toolkit_slug')

    def __str__(self):
        return f'{self.org} · {self.toolkit_slug}'
