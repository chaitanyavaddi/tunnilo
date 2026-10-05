"""django-q entry points for web knowledge. Ids, not rows — see orchestration.tasks."""
from datetime import timedelta

from django.utils import timezone

from knowledge.models import KnowledgeSource
from knowledge.service import KnowledgeService

_EVERY = {
    KnowledgeSource.Refresh.DAILY: timedelta(days=1),
    KnowledgeSource.Refresh.WEEKLY: timedelta(days=7),
}


def fetch_source(source_id: int):
    source = KnowledgeSource.objects.filter(pk=source_id, is_active=True).select_related('org').first()
    if source is not None and source.file_url:
        KnowledgeService.fetch(source)


def refresh_due():
    """Hourly: queue every web source whose refresh interval has passed."""
    now = timezone.now()
    for refresh, every in _EVERY.items():
        due = (KnowledgeSource.objects
               .filter(is_active=True, refresh=refresh)
               .exclude(file_url='')
               .exclude(fetch_status=KnowledgeSource.Fetch.PENDING)
               .filter(fetched_at__lt=now - every))
        for source in due:
            KnowledgeSource.objects.filter(pk=source.pk).update(
                fetch_status=KnowledgeSource.Fetch.PENDING)
            KnowledgeService.queue_fetch(source)
