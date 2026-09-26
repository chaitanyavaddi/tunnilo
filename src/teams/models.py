from django.db import models
from django.conf import settings

from core.models import BaseModel


class Team(BaseModel):
    org        = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='teams')
    name       = models.CharField(max_length=200)
    slug       = models.SlugField(max_length=200)
    bio        = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='created_teams')

    class Meta:
        ordering = ['name']
        unique_together = ('org', 'slug')

    def __str__(self):
        return f"{self.name} ({self.org})"


class TeamMember(models.Model):
    class Role(models.TextChoices):
        ADMIN  = 'admin',  'Admin'
        MEMBER = 'member', 'Member'

    team       = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='members')
    user       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='team_memberships')
    role       = models.CharField(max_length=20, choices=Role.choices, default=Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('team', 'user')
        indexes = [
            models.Index(fields=['team', 'role'], name='teammember_team_role_idx'),
            models.Index(fields=['user', 'team'], name='teammember_user_team_idx'),
        ]

    def __str__(self):
        return f"{self.user} → {self.team} ({self.role})"
