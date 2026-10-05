from urllib.parse import urlparse

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from core.naming import AutoName
from knowledge import files, web
from knowledge.access import LibraryAccess, Scope
from knowledge.models import KnowledgeSource
from orgs.rules import is_org_admin
from teams.models import Team

Level = KnowledgeSource.Level
SourceType = KnowledgeSource.SourceType

# What an uploaded file is recorded as. The extractor already turned each of
# these into text; the type is what the Library shows beside the name.
_SOURCE_TYPE = {
    files.PDF: SourceType.PDF,
    files.DOCX: SourceType.DOCX,
    files.XLSX: SourceType.EXCEL,
    files.CSV: SourceType.CSV,
    files.TEXT: SourceType.TEXT_FILE,
}


class KnowledgeService:
    @staticmethod
    def get_sources(org):
        return KnowledgeSource.objects.filter(org=org).order_by('name')

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return KnowledgeSource.objects.filter(org=org, slug=slugify(name)).exists()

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
        files_ = KnowledgeSource.objects.filter(org=org, level=Level.ORG).prefetch_related('teams')
        if not is_org_admin(user, org):
            mine = Team.objects.filter(org=org, members__user=user)
            files_ = files_.filter(
                availability=KnowledgeSource.Availability.ALL) | files_.filter(teams__in=mine)
        return files_.distinct().order_by('name')

    @staticmethod
    def team_library(team):
        """The team's own files, then the org files made available to it."""
        return LibraryAccess.for_team(team).order_by('level', 'name')

    # ── Creating ──────────────────────────────────────────────────────

    @staticmethod
    def create_inline(org, user, name: str, content: str = ''):
        """A source added from the operation editor. Inline text, because
        that is the one kind a person can produce without leaving the page —
        a file goes to the Library."""
        return KnowledgeService._create(
            org, user, name=name, scope=Scope(level=Level.ORG),
            source_type=SourceType.STRING, content=(content or '').strip())

    @staticmethod
    def create(org, user, *, name: str, scope: Scope, content: str = '', upload=None):
        """A document in a library — an uploaded file, or pasted text.

        Raises files.FileRejected with a message fit to show the person.
        """
        if upload is None:
            return KnowledgeService._create(
                org, user, name=name, scope=scope,
                source_type=SourceType.STRING, content=(content or '').strip())

        stored = files.store(org, upload)
        try:
            return KnowledgeService._create(
                org, user, name=name or stored.original_name, scope=scope,
                source_type=KnowledgeService._type_of(stored), **KnowledgeService._file_fields(stored))
        except Exception:
            files.remove(stored.storage_key)
            raise

    @staticmethod
    def create_link(org, user, *, url: str, scope: Scope, name: str = '',
                    whole_site: bool = False, max_pages: int = 0,
                    refresh: str = KnowledgeSource.Refresh.MANUAL):
        """A web page, a linked document or a whole site, saved as knowledge.

        The row is created straight away and fetched on the background queue —
        a crawl can take minutes. Raises web.LinkRejected for links refused
        outright (not a URL, YouTube, a social network).
        """
        url = url.strip()
        kind = web.classify(url, whole_site=whole_site)
        source_type = {web.WEBSITE: SourceType.WEBSITE, web.PAGE: SourceType.URL}.get(
            kind, SourceType.TEXT_FILE)
        if refresh not in KnowledgeSource.Refresh.values:
            refresh = KnowledgeSource.Refresh.MANUAL
        source = KnowledgeService._create(
            org, user, name=name or web._host(url) + (urlparse(url).path.rstrip('/') or ''),
            scope=scope, source_type=source_type, file_url=url,
            max_pages=min(max(int(max_pages or 0), 0), web.MAX_PAGES) if kind == web.WEBSITE else 0,
            refresh=refresh, fetch_status=KnowledgeSource.Fetch.PENDING)
        KnowledgeService.queue_fetch(source)
        return source

    @staticmethod
    def queue_fetch(source):
        from django_q.tasks import async_task
        from core.queues import BACKGROUND
        transaction.on_commit(lambda: async_task(
            'knowledge.tasks.fetch_source', source_id=source.pk, cluster=BACKGROUND))

    @staticmethod
    def fetch(source):
        """Fetch a web source now and keep the text. A failure is recorded on
        the row, and the last good copy is kept rather than wiped."""
        kind = (web.WEBSITE if source.source_type == SourceType.WEBSITE
                else web.classify(source.file_url))
        try:
            fetched = web.fetch(source.file_url, kind, org=source.org, max_pages=source.max_pages)
        except (web.LinkRejected, files.FileRejected) as rejected:
            return KnowledgeService._fetched(source, error=str(rejected))
        except Exception:
            return KnowledgeService._fetched(source, error='The page could not be read.')

        old_key = source.storage_key
        if fetched.stored is not None:
            for field, value in KnowledgeService._file_fields(fetched.stored).items():
                setattr(source, field, value)
            source.source_type = KnowledgeService._type_of(fetched.stored)
        source.extracted_text = fetched.text
        KnowledgeService._fetched(source)
        if fetched.stored is not None and old_key and old_key != source.storage_key:
            files.remove(old_key)
        return source

    @staticmethod
    def _fetched(source, error=''):
        source.fetch_status = (KnowledgeSource.Fetch.FAILED if error
                               else KnowledgeSource.Fetch.READY)
        source.fetch_error = error[:500]
        if not error:
            source.fetched_at = timezone.now()
        source.save()
        return source

    @staticmethod
    def replace_file(source, upload):
        """New bytes for an existing file document; the old object goes once
        the row points at the new one."""
        stored = files.store(source.org, upload)
        old_key = source.storage_key
        for field, value in KnowledgeService._file_fields(stored).items():
            setattr(source, field, value)
        source.source_type = KnowledgeService._type_of(stored)
        source.save()
        files.remove(old_key)
        return source

    @staticmethod
    def rename(source, name: str, content: str = None):
        source.name = name[:200]
        update = ['name', 'updated_at']
        if content is not None and source.source_type == SourceType.STRING:
            source.content = content.strip()
            update.append('content')
        source.save(update_fields=update)
        return source

    @staticmethod
    def _create(org, user, *, name, scope, source_type, **fields):
        name = (name or 'Untitled').strip()[:200]
        with transaction.atomic():
            slug = AutoName.unique_slug(
                slugify(name) or 'document',
                KnowledgeSource.objects.filter(org=org).values_list('slug', flat=True))
            source = KnowledgeSource.objects.create(
                org=org, name=name, slug=slug, source_type=source_type, created_by=user,
                level=scope.level, team_id=scope.team_id, agent_id=scope.agent_id,
                availability=scope.availability, **fields)
            if scope.level == Level.ORG and scope.availability == KnowledgeSource.Availability.SELECTED:
                source.teams.set(scope.team_ids)
        return source

    @staticmethod
    def _file_fields(stored) -> dict:
        return dict(
            storage_key=stored.storage_key, original_name=stored.original_name,
            content_type=stored.content_type, size=stored.size, extracted_text=stored.text)

    @staticmethod
    def _type_of(stored):
        kind, _ = files.KINDS[files._extension(stored.original_name)]
        return _SOURCE_TYPE[kind]

    # ── Changing scope, deleting ──────────────────────────────────────

    @staticmethod
    def set_scope(source, scope: Scope):
        """Move a file between levels or change who it is available to.

        Refused with ScopeBlocked while operations outside the new scope still
        use it — the person changing it removes those links first.
        """
        LibraryAccess.check_rescope(source, scope)
        source.level = scope.level
        source.team_id = scope.team_id
        source.agent_id = scope.agent_id
        source.availability = scope.availability
        source.save(update_fields=['level', 'team', 'agent', 'availability', 'updated_at'])
        source.teams.set(scope.team_ids if scope.availability == KnowledgeSource.Availability.SELECTED else [])
        return source

    @staticmethod
    def delete(source):
        """Refused with ScopeBlocked while any operation still uses it."""
        LibraryAccess.check_delete(source)
        key = source.storage_key
        source.delete()
        files.remove(key)
