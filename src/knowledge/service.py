"""Creating, reading and scoping library sources.

A source is born in one of two ways. The Add knowledge dialog makes drafts —
rows only their author sees, kept on the server so the dialog survives a
reload — and `commit_drafts` turns them into sources in one go. Code paths
that add one thing directly (an upload from an operation, a test) use
`create_*`. Either way the reading happens on the background queue:
`queue_process` → `process`, which calls the engine and stores the markdown.
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from core.naming import AutoName
from knowledge import engine, files
from knowledge.access import LibraryAccess, Scope
from knowledge.engine import IngestError
from knowledge.engine.ingest import MAX_SITE_PAGES
from knowledge.engine.links import YOUTUBE, classify, host
from knowledge.models import KnowledgeSource
from orgs.rules import is_org_admin
from teams.models import Team

logger = logging.getLogger(__name__)

Kind = KnowledgeSource.Kind
Level = KnowledgeSource.Level
Status = KnowledgeSource.Status

# Where a draft waits: invisible to every listing until it is committed, and
# shaped so the level constraint holds (an org row selected for no team).
_DRAFT_SCOPE = dict(level=Level.ORG, availability=KnowledgeSource.Availability.SELECTED)

DRAFT_DAYS = 7


class KnowledgeService:

    # ── Which libraries a person sees ─────────────────────────────────

    @staticmethod
    def teams_for(user, org):
        """Teams whose library this person can open. Org admins see every team's."""
        teams = Team.objects.filter(org=org).order_by('name')
        if is_org_admin(user, org):
            return teams
        return teams.filter(members__user=user).distinct()

    @staticmethod
    def org_library(user, org):
        """The org library. Admins see all of it; everyone else sees the files
        available to at least one of their teams."""
        rows = (KnowledgeSource.objects.filter(org=org, level=Level.ORG)
                .exclude(status=Status.DRAFT).prefetch_related('teams'))
        if not is_org_admin(user, org):
            mine = Team.objects.filter(org=org, members__user=user)
            rows = rows.filter(
                availability=KnowledgeSource.Availability.ALL) | rows.filter(teams__in=mine)
        return rows.distinct().order_by('name')

    @staticmethod
    def team_library(team):
        """The team's own files, then the org files made available to it."""
        return LibraryAccess.for_team(team).order_by('level', 'name')

    # ── Drafts: the Add knowledge dialog ──────────────────────────────

    @staticmethod
    def drafts(user, org, context: str):
        return KnowledgeSource.objects.filter(
            org=org, created_by=user, status=Status.DRAFT, draft_context=context
        ).order_by('created_at')

    @staticmethod
    def draft_file(org, user, context, upload):
        """The original goes to storage now, so a reload loses nothing."""
        stored = files.store_original(org, upload)
        return KnowledgeService._new(
            org, user, name=stored.original_name, kind=Kind.FILE, status=Status.DRAFT,
            draft_context=context, storage_key=stored.storage_key,
            original_name=stored.original_name, content_type=stored.content_type,
            size=stored.size, **_DRAFT_SCOPE)

    @staticmethod
    def draft_link(org, user, context, url: str, *, refresh=None):
        """A web page or a YouTube video. Raises IngestError for links refused
        outright (not a URL, a social network)."""
        url = url.strip()
        kind = Kind.YOUTUBE if classify(url) == YOUTUBE else Kind.PAGE
        return KnowledgeService._new(
            org, user, name=_name_for(url), kind=kind, status=Status.DRAFT,
            draft_context=context, url=url, refresh=_refresh(refresh, kind), **_DRAFT_SCOPE)

    @staticmethod
    def draft_website(org, user, context, url: str, page_urls: list, *, refresh=None):
        url = url.strip()
        classify(url)
        pages = [u for u in dict.fromkeys(page_urls) if u][:MAX_SITE_PAGES]
        if not pages:
            raise IngestError('Pick at least one page.')
        return KnowledgeService._new(
            org, user, name=host(url), kind=Kind.WEBSITE, status=Status.DRAFT,
            draft_context=context, url=url, page_urls=pages,
            refresh=_refresh(refresh, Kind.WEBSITE), **_DRAFT_SCOPE)

    @staticmethod
    def draft_text(org, user, context, name: str, content: str):
        if not (name or '').strip() or not (content or '').strip():
            raise IngestError('Give the text a name and some content.')
        return KnowledgeService._new(
            org, user, name=name, kind=Kind.TEXT, status=Status.DRAFT,
            draft_context=context, content=content.strip(), **_DRAFT_SCOPE)

    @staticmethod
    def discard_draft(source):
        if source.status != Status.DRAFT:
            return
        files.remove(source.storage_key)
        source.delete()

    @staticmethod
    def commit_drafts(user, org, context: str, scope: Scope) -> list:
        """Every draft in this dialog becomes a source with this scope, and
        starts being read. Returns the sources."""
        committed = []
        with transaction.atomic():
            for source in KnowledgeService.drafts(user, org, context).select_for_update():
                KnowledgeService._apply_scope(source, scope)
                source.draft_context = ''
                source.status = Status.QUEUED
                source.save()
                committed.append(source)
        for source in committed:
            KnowledgeService.queue_process(source)
        return committed

    @staticmethod
    def expire_drafts():
        """Drafts nobody came back to. Run from the refresh job."""
        cutoff = timezone.now() - timedelta(days=DRAFT_DAYS)
        for source in KnowledgeSource.objects.filter(status=Status.DRAFT, updated_at__lt=cutoff):
            KnowledgeService.discard_draft(source)

    # ── Creating directly ─────────────────────────────────────────────

    @staticmethod
    def create_text(org, user, *, name: str, content: str, scope: Scope):
        source = KnowledgeService._new(
            org, user, name=name, kind=Kind.TEXT, status=Status.QUEUED,
            content=(content or '').strip(), **_scope_fields(scope))
        _set_teams(source, scope)
        KnowledgeService.queue_process(source)
        return source

    @staticmethod
    def create_file(org, user, *, upload, scope: Scope, name: str = ''):
        stored = files.store_original(org, upload)
        source = KnowledgeService._new(
            org, user, name=name or stored.original_name, kind=Kind.FILE, status=Status.QUEUED,
            storage_key=stored.storage_key, original_name=stored.original_name,
            content_type=stored.content_type, size=stored.size, **_scope_fields(scope))
        _set_teams(source, scope)
        KnowledgeService.queue_process(source)
        return source

    @staticmethod
    def create_link(org, user, *, url: str, scope: Scope, name: str = '', refresh=None):
        url = url.strip()
        kind = Kind.YOUTUBE if classify(url) == YOUTUBE else Kind.PAGE
        source = KnowledgeService._new(
            org, user, name=name or _name_for(url), kind=kind, status=Status.QUEUED,
            url=url, refresh=_refresh(refresh, kind), **_scope_fields(scope))
        _set_teams(source, scope)
        KnowledgeService.queue_process(source)
        return source

    @staticmethod
    def create_inline(org, user, name: str, content: str = ''):
        """Kept for the operation editor's inline text path."""
        return KnowledgeService.create_text(
            org, user, name=name, content=content, scope=Scope(level=Level.ORG))

    # ── Reading (the background half) ─────────────────────────────────

    @staticmethod
    def queue_process(source):
        if source.kind == Kind.TEXT:
            # Nothing to fetch or parse — no reason to make anyone wait.
            transaction.on_commit(lambda: KnowledgeService.process(source))
            return
        from django_q.tasks import async_task
        from core.queues import BACKGROUND
        transaction.on_commit(lambda: async_task(
            'knowledge.tasks.process_source', source_id=source.pk, cluster=BACKGROUND))

    @staticmethod
    def process(source):
        """Read a source through the engine and keep the markdown.

        A failure is recorded on the row in words fit to show, and the last
        good reading is kept rather than wiped — a refresh that fails must not
        take knowledge away from agents that were using it.
        """
        source.status, source.progress, source.error = Status.PROCESSING, _progress(source), ''
        source.save(update_fields=['status', 'progress', 'error', 'updated_at'])
        try:
            result = KnowledgeService._read(source)
        except IngestError as error:
            return KnowledgeService._finish(source, error=str(error))
        except Exception:
            logger.exception('Reading knowledge source %s failed', source.pk)
            return KnowledgeService._finish(source, error='Something went wrong reading this.')

        source.extracted_text = result.markdown
        source.provider = result.provider
        source.credits_used += result.credits
        if result.title and source.kind in (Kind.PAGE, Kind.YOUTUBE) and source.name == _name_for(source.url):
            source.name = result.title[:200]
        try:
            source.markdown_key = files.store_markdown(source, result.markdown)
        except Exception:
            logger.exception('Storing markdown for source %s failed', source.pk)
        return KnowledgeService._finish(source)

    @staticmethod
    def _read(source):
        if source.kind == Kind.TEXT:
            return engine.Ingested(source.content, provider='text', pages=1)
        if source.kind == Kind.FILE:
            return engine.ingest_file(files.read_original(source), source.original_name)
        if source.kind == Kind.WEBSITE:
            return engine.ingest_pages(source.page_urls or [source.url])
        if source.kind == Kind.YOUTUBE:
            return engine.ingest_youtube(source.url)
        return engine.ingest_page(source.url)

    @staticmethod
    def _finish(source, error=''):
        source.status = Status.FAILED if error else Status.READY
        source.error = error[:500]
        source.progress = ''
        if not error:
            source.processed_at = timezone.now()
        source.save()
        return source

    # ── Editing ───────────────────────────────────────────────────────

    @staticmethod
    def replace_file(source, upload):
        """New bytes for a file source; the old ones go once it points at the new."""
        stored = files.store_original(source.org, upload)
        old = (source.storage_key, source.markdown_key)
        source.storage_key, source.original_name = stored.storage_key, stored.original_name
        source.content_type, source.size = stored.content_type, stored.size
        source.markdown_key = ''
        source.status = Status.QUEUED
        source.save()
        files.remove(*old)
        KnowledgeService.queue_process(source)
        return source

    @staticmethod
    def rename(source, name: str, content: str = None):
        source.name = name[:200]
        if content is not None and source.kind == Kind.TEXT and content.strip() != source.content:
            source.content = content.strip()
            source.status = Status.QUEUED
            source.save()
            KnowledgeService.queue_process(source)
            return source
        source.save(update_fields=['name', 'updated_at'])
        return source

    @staticmethod
    def read_again(source, refresh=None):
        if refresh in KnowledgeSource.Refresh.values:
            source.refresh = refresh
        source.status = Status.QUEUED
        source.save(update_fields=['refresh', 'status', 'updated_at'])
        KnowledgeService.queue_process(source)
        return source

    # ── Scope, deleting ───────────────────────────────────────────────

    @staticmethod
    def set_scope(source, scope: Scope):
        """Move a source between levels or change who it is available to.

        Refused with ScopeBlocked while operations outside the new scope still
        use it — the person changing it removes those links first.
        """
        LibraryAccess.check_rescope(source, scope)
        KnowledgeService._apply_scope(source, scope)
        from knowledge.folders import Folders
        if source.folder_id and not Folders.belongs(source, source.folder):
            source.folder = None  # filed in the library it just left
        source.save(update_fields=['level', 'team', 'agent', 'availability', 'folder', 'updated_at'])
        return source

    @staticmethod
    def delete(source):
        """Refused with ScopeBlocked while any operation still uses it."""
        LibraryAccess.check_delete(source)
        keys = (source.storage_key, source.markdown_key)
        source.delete()
        files.remove(*keys)

    # ── Internals ─────────────────────────────────────────────────────

    @staticmethod
    def _apply_scope(source, scope: Scope):
        for field, value in _scope_fields(scope).items():
            setattr(source, field, value)
        if source.pk:
            _set_teams(source, scope)

    @staticmethod
    def _new(org, user, *, name, **fields):
        name = (name or 'Untitled').strip()[:200]
        with transaction.atomic():
            slug = AutoName.unique_slug(
                slugify(name)[:180] or 'source',
                KnowledgeSource.objects.filter(org=org).values_list('slug', flat=True))
            return KnowledgeSource.objects.create(
                org=org, name=name, slug=slug, created_by=user, **fields)


def _scope_fields(scope: Scope) -> dict:
    return dict(level=scope.level, team_id=scope.team_id, agent_id=scope.agent_id,
                availability=scope.availability)


def _set_teams(source, scope: Scope):
    source.teams.set(scope.team_ids if (scope.level == Level.ORG and
                                        scope.availability == KnowledgeSource.Availability.SELECTED)
                     else [])


def _refresh(value, kind):
    if kind == Kind.YOUTUBE:  # a published video does not change
        return KnowledgeSource.Refresh.MANUAL
    return value if value in KnowledgeSource.Refresh.values else KnowledgeSource.Refresh.MANUAL


def _name_for(url: str) -> str:
    from urllib.parse import urlparse
    path = urlparse(url).path.rstrip('/')
    return (host(url) + path)[:200] or url[:200]


def _progress(source) -> str:
    return {
        Kind.FILE: 'Parsing the file',
        Kind.PAGE: 'Reading the page',
        Kind.WEBSITE: f'Reading {len(source.page_urls or [])} pages',
        Kind.YOUTUBE: 'Watching the video — this can take a few minutes',
        Kind.TEXT: 'Saving',
    }.get(source.kind, 'Processing')
