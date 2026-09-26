"""A pause where an agent needs a named person to say yes.

DECISIONS section 9: ivory means Tunnilo proposes, you decide, and this is the
definition of it. An approval renders inline in the transcript rather than in
a queue of its own, because the decision needs the conversation around it to
make sense — "approve this?" with no thread attached is a question nobody can
answer well.

Lives in `tasks` rather than in its own app: an approval belongs to the work
it is blocking, the same way a chat does, and an entity app may not import a
domain app (see the import-linter contract in pyproject.toml).
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import BaseModel


class ApprovalQuerySet(models.QuerySet):
    def pending(self):
        return self.filter(status=ApprovalRequest.Status.PENDING)

    def waiting_on(self, user):
        """What this person owes a decision on — the Home brief's last
        clause, and the only clause that is always present."""
        return self.pending().filter(requested_of=user)


class ApprovalRequest(BaseModel):

    class Status(models.TextChoices):
        PENDING  = 'pending',  'Pending'
        APPROVED = 'approved', 'Approved'
        DECLINED = 'declined', 'Declined'

    objects = ApprovalQuerySet.as_manager()

    org  = models.ForeignKey('orgs.Organization', on_delete=models.CASCADE, related_name='approvals')
    # Where it is shown. A task approval renders in that task's chat; an
    # approval raised in an agent's test chat has no task at all, which is
    # why this is nullable and `chat` is not.
    task = models.ForeignKey('tasks.TunnelTask', on_delete=models.CASCADE, null=True, blank=True, related_name='approvals')
    chat = models.ForeignKey('chats.Chat', on_delete=models.CASCADE, related_name='approvals')
    run  = models.ForeignKey('chats.ChatRun', on_delete=models.SET_NULL, null=True, blank=True, related_name='approvals')

    # What was about to happen. `tool` is the OperationTool link rather than
    # the Tool, because the approval setting lives on the link — the same tool
    # needs asking on one operation and not on another.
    operation = models.ForeignKey('agents.Operation', on_delete=models.SET_NULL, null=True, blank=True, related_name='approvals')
    tool      = models.ForeignKey('agents.OperationTool', on_delete=models.SET_NULL, null=True, blank=True, related_name='approvals')

    requested_by_agent = models.ForeignKey('agents.Agent', on_delete=models.CASCADE, related_name='approvals_raised')
    requested_of       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='approvals_owed')

    # One sentence, in the agent's own words, saying what it wants to do.
    # Stored rather than rebuilt from `payload` at render time: the wording is
    # what the approver actually agreed to, and regenerating it later could
    # quietly change what the record says they said yes to.
    action_summary = models.CharField(max_length=500)
    payload        = models.JSONField(default=dict, blank=True)

    status     = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approvals_decided')
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['requested_of', 'status'], name='approval_owed_idx'),
            models.Index(fields=['chat', 'created_at'], name='approval_chat_idx'),
        ]

    def __str__(self):
        return f'{self.requested_by_agent.name}: {self.action_summary[:40]}'

    @property
    def is_pending(self) -> bool:
        return self.status == ApprovalRequest.Status.PENDING


class ApprovalService:

    @staticmethod
    def ask(*, org, chat, agent, of, summary, task=None, run=None,
            operation=None, tool=None, payload=None) -> ApprovalRequest:
        return ApprovalRequest.objects.create(
            org=org, chat=chat, task=task, run=run, operation=operation, tool=tool,
            requested_by_agent=agent, requested_of=of,
            action_summary=summary[:500], payload=payload or {},
        )

    @staticmethod
    def decide(approval, *, approved: bool, by) -> ApprovalRequest:
        """Records the answer, once.

        A decision that has already been made is returned unchanged rather
        than overwritten: two people clicking Approve a second apart must not
        produce two different records of who allowed it.
        """
        if not approval.is_pending:
            return approval
        approval.status = (ApprovalRequest.Status.APPROVED if approved
                           else ApprovalRequest.Status.DECLINED)
        approval.decided_by = by
        approval.decided_at = timezone.now()
        approval.save(update_fields=['status', 'decided_by', 'decided_at', 'updated_at'])
        return approval

    @staticmethod
    def waiting_on(org, user) -> int:
        return ApprovalRequest.objects.filter(org=org).waiting_on(user).count()
