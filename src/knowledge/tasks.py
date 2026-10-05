"""django-q entry points for knowledge. Ids, not rows — see orchestration.tasks."""
from datetime import timedelta

from django.utils import timezone

from knowledge.models import KnowledgeSource
from knowledge.service import KnowledgeService

_EVERY = {
    KnowledgeSource.Refresh.DAILY: timedelta(days=1),
    KnowledgeSource.Refresh.WEEKLY: timedelta(days=7),
}


def process_source(source_id: int):
    source = (KnowledgeSource.objects.filter(pk=source_id, is_active=True)
              .exclude(status=KnowledgeSource.Status.DRAFT).select_related('org').first())
    if source is not None:
        KnowledgeService.process(source)


# Jobs queued before the rename name the old function.
fetch_source = process_source


def refresh_due():
    """Hourly: queue every web source whose refresh interval has passed, and
    clear drafts nobody came back to."""
    now = timezone.now()
    for refresh, every in _EVERY.items():
        due = (KnowledgeSource.objects
               .filter(is_active=True, refresh=refresh,
                       kind__in=[KnowledgeSource.Kind.PAGE, KnowledgeSource.Kind.WEBSITE],
                       status__in=[KnowledgeSource.Status.READY, KnowledgeSource.Status.FAILED])
               .filter(processed_at__lt=now - every))
        for source in due:
            KnowledgeService.read_again(source)
    KnowledgeService.expire_drafts()
