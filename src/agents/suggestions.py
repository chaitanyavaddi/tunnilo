"""The keep-current loop: Tunnilo drafts an operation update, the owner decides.

DECISIONS section 12. Built now, hidden until FEATURES['keep_current_loop'] is
on — the model and the review flow exist so that switching it on is a flag,
not a migration, but nothing in the UI offers it yet.

The shape matters more than the plumbing. A suggested update is a *draft
diff* against one operation, attributed to where it came from, and it is
ivory: Tunnilo proposes, the owner decides. It never edits an operation
directly, which is the whole point — an agent that silently rewrote its own
instructions would be an agent nobody could vouch for.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseModel


class SuggestedUpdateQuerySet(models.QuerySet):
    def pending(self):
        return self.filter(status=SuggestedUpdate.Status.PENDING)

    def for_owner(self, user):
        """Suggestions against operations this person's agents own. The owner
        of the agent is who keeps it current (DECISIONS section 1), so they
        are who gets asked."""
        return self.pending().filter(operation__agent__owner=user)


class SuggestedUpdate(BaseModel):

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        ACCEPTED  = 'accepted',  'Accepted'
        DISMISSED = 'dismissed', 'Dismissed'

    objects = SuggestedUpdateQuerySet.as_manager()

    org       = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='suggested_updates')
    operation = models.ForeignKey('agents.Operation', on_delete=models.CASCADE, related_name='suggested_updates')

    # Where it came from, in the words the ivory block shows: "Suggested from
    # #content". Free text rather than a channel FK because the sources
    # DECISIONS lists are not all channels — a meeting transcript and a Linear
    # issue are not ChannelConnections.
    source_label = models.CharField(max_length=200, blank=True, default='')
    source_ref   = models.CharField(max_length=200, blank=True, default='')

    # The proposed body, and the body it was proposed against. Both stored:
    # an operation edited by hand after a suggestion was drafted makes the
    # diff stale, and without the original there is no way to notice.
    proposed_html = models.TextField()
    based_on_html = models.TextField(blank=True, default='')

    status     = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='decided_suggestions')
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['operation', 'status'], name='suggestion_operation_idx'),
        ]

    def __str__(self):
        return f'Update to {self.operation.name}'

    @property
    def is_pending(self) -> bool:
        return self.status == SuggestedUpdate.Status.PENDING

    @property
    def is_stale(self) -> bool:
        """Whether the operation moved under the suggestion.

        A diff against a body somebody has since rewritten is not a diff any
        more, and accepting it would throw their edit away.
        """
        return bool(self.based_on_html) and self.based_on_html != self.operation.skill.body_html


class SuggestionService:

    @staticmethod
    def enabled() -> bool:
        return bool(getattr(settings, 'FEATURES', {}).get('keep_current_loop'))

    @staticmethod
    def draft(*, operation, proposed_html, source_label='', source_ref='') -> SuggestedUpdate:
        return SuggestedUpdate.objects.create(
            org=operation.org, operation=operation,
            proposed_html=proposed_html,
            based_on_html=operation.skill.body_html,
            source_label=source_label, source_ref=source_ref,
        )

    @staticmethod
    def accept(suggestion, *, by):
        """Applies the draft to the operation, through the same service a
        person's own edit goes through — so a suggestion cannot write anything
        a person could not have written themselves.

        Refuses a stale one rather than clobbering the newer body.
        """
        from agents.operations import OperationService

        if not suggestion.is_pending or suggestion.is_stale:
            return suggestion
        OperationService.autosave(suggestion.operation, body_html=suggestion.proposed_html)
        return SuggestionService._close(suggestion, SuggestedUpdate.Status.ACCEPTED, by)

    @staticmethod
    def dismiss(suggestion, *, by):
        if not suggestion.is_pending:
            return suggestion
        return SuggestionService._close(suggestion, SuggestedUpdate.Status.DISMISSED, by)

    @staticmethod
    def _close(suggestion, status, by):
        suggestion.status = status
        suggestion.decided_by = by
        suggestion.decided_at = timezone.now()
        suggestion.save(update_fields=['status', 'decided_by', 'decided_at', 'updated_at'])
        return suggestion

    @staticmethod
    def pending_for(operation) -> int:
        """The "1 update" chip on an operation row — 0 while the flag is off,
        so the entry point stays hidden without every caller checking."""
        if not SuggestionService.enabled():
            return 0
        return SuggestedUpdate.objects.filter(operation=operation).pending().count()
