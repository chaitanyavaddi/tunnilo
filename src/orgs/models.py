from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.conf import settings


class Organization(models.Model):
    name            = models.CharField(max_length=200)
    subdomain       = models.CharField(max_length=100, unique=True)
    bio             = models.TextField(blank=True, default='')
    # No brand columns. The palette is fixed for now (see
    # core.context_processors.brand and static/css/app.css): org settings is
    # not built, and the four that used to live here were the OLD four-colour
    # scheme — primary/soft/secondary/background — which does not map onto the
    # seven themeable tokens the new design has.
    #
    # Leaving them in place was not harmless: `brand_primary` still held
    # #a03e10, and the context processor picked it up as an override, so every
    # button in the rebuilt UI came out terracotta. When org settings lands it
    # adds the seven it actually needs.
    custom_domain        = models.CharField(max_length=255, blank=True)
    custom_domain_verified = models.BooleanField(default=False)
    avatar          = models.URLField(blank=True)
    logo_display    = models.CharField(max_length=20, default='name', choices=[
        ('avatar',      'Avatar'),
        ('avatar_name', 'Avatar + Name'),
        ('name',        'Name'),
    ])
    nav_sticky      = models.CharField(max_length=20, default='always', choices=[
        ('none',    'No sticky'),
        ('always',  'Sticky'),
        ('desktop', 'Desktop only'),
        ('mobile',  'Mobile only'),
    ])
    is_active       = models.BooleanField(default=True)
    created_at      = models.DateTimeField(auto_now_add=True)
    updated_at      = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    def absolute_url(self, path='/'):
        """The one place that turns "this org" into a real URL — every
        redirect/cache-purge/link builder should go through this rather than
        formatting f'{subdomain}.{main}' itself, since that pattern is wrong
        for exactly one org: under SINGLE_TENANT_SUBDOMAIN (see
        core.middleware), that org's "subdomain" already *is* MAIN_DOMAIN, so
        prefixing it again builds a real-looking but unreachable two-level
        subdomain (certa.tunnel.certa.dev) instead of the bare host it's
        actually served on.
        """
        scheme = 'http' if settings.DEBUG else 'https'
        main = getattr(settings, 'MAIN_DOMAIN', 'localhost:8000')
        if self.subdomain == getattr(settings, 'SINGLE_TENANT_SUBDOMAIN', None):
            return f'{scheme}://{main}{path}'
        return f'{scheme}://{self.subdomain}.{main}{path}'


class OrgMember(models.Model):
    class Role(models.TextChoices):
        OWNER  = "owner",  "Owner"
        EDITOR = "editor", "Editor"
        VIEWER = "viewer", "Viewer"

    user       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="org_memberships")
    org        = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="members")
    role       = models.CharField(max_length=20, choices=Role.choices, default=Role.OWNER)
    # Persisted sidebar team pick — DB-backed (not session) so it survives a
    # refresh, logout/login, or a different browser. Nullable: cleared if the
    # team is deleted, falls back to the user's first team (see
    # teams.service.TeamService.get_current_team).
    current_team = models.ForeignKey('teams.Team', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("org", "user")
        indexes = [
            models.Index(fields=['org', 'role'], name='orgmember_org_role_idx'),
            models.Index(fields=['user', 'org'], name='orgmember_user_org_idx'),
        ]

    def __str__(self):
        return f"{self.user} → {self.org} ({self.role})"


@receiver(post_save, sender=Organization)
def _on_org_save(sender, instance, **kwargs):
    from core.cloudflare import purge_org_cache
    purge_org_cache(instance)
