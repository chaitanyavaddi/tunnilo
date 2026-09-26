from django.conf import settings
from django.db import models

from events.catalogue import EventType, icon_for


class Event(models.Model):
    """One event at rest — the Activity tab's whole data source.

    Deliberately wide rather than generic: the four nullable scopes below are
    exactly what the product queries by, and a GenericForeignKey would trade a
    cheap indexed filter for a join nobody needs.

    Every scope is SET_NULL. An audit trail that a delete can erase is not an
    audit trail: deleting a ticket used to take its own history with it,
    including the record that it was deleted. The row survives its subject,
    which is what `payload` carries the ids for.
    """

    org    = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='events')
    type   = models.CharField(max_length=60, choices=EventType.choices)
    summary = models.CharField(max_length=500, blank=True, default='')

    actor  = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='events')
    agent  = models.ForeignKey('agents.Agent', on_delete=models.SET_NULL, null=True, blank=True, related_name='events')
    task   = models.ForeignKey('tasks.TunnelTask', on_delete=models.SET_NULL, null=True, blank=True, related_name='events')
    chat   = models.ForeignKey('chats.Chat', on_delete=models.SET_NULL, null=True, blank=True, related_name='events')
    group  = models.ForeignKey('agents.AgentGroup', on_delete=models.SET_NULL, null=True, blank=True, related_name='events')

    payload    = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ['created_at', 'pk']
        indexes = [
            models.Index(fields=['task', 'created_at'], name='event_task_idx'),
            models.Index(fields=['org', '-created_at'], name='event_org_recent_idx'),
            models.Index(fields=['chat', 'created_at'], name='event_chat_idx'),
        ]

    def __str__(self):
        return f'{self.type} — {self.summary}'[:80]

    @property
    def icon(self):
        return icon_for(self.type)

    @property
    def namespace(self):
        return self.type.split(':', 1)[0] if ':' in self.type else ''

    @property
    def actor_label(self):
        """Who did it, in one word fit for a feed row."""
        if self.agent_id:
            return self.agent.name
        if self.actor_id:
            return self.actor.display_name
        return 'System'
