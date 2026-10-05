from django.utils.text import slugify

from knowledge.access import LibraryAccess, Scope
from knowledge.models import KnowledgeSource


class KnowledgeService:
    @staticmethod
    def get_sources(org):
        return KnowledgeSource.objects.filter(org=org).order_by('name')

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return KnowledgeSource.objects.filter(org=org, slug=slugify(name)).exists()

    @staticmethod
    def create_inline(org, user, name: str, content: str = ''):
        """A source added from the operation editor. Inline text, because
        that is the one kind a person can produce without leaving the page —
        a file goes to the Library."""
        from core.naming import AutoName
        slug = AutoName.unique_slug(
            slugify(name),
            KnowledgeSource.objects.filter(org=org).values_list('slug', flat=True))
        return KnowledgeSource.objects.create(
            org=org, name=name[:200], slug=slug,
            source_type=KnowledgeSource.SourceType.STRING,
            content=(content or '').strip(), created_by=user,
        )

    @staticmethod
    def create_source(org, user, data):
        return KnowledgeSource.objects.create(
            org=org,
            name=data.name,
            slug=slugify(data.name),
            source_type=data.source_type,
            created_by=user,
        )

    @staticmethod
    def update_source(source, data):
        source.name              = data.name
        source.source_type        = data.source_type
        source.content              = data.content
        source.file_url               = data.file_url
        source.embedder_provider        = data.embedder_provider
        source.collection_name             = data.collection_name
        source.save()
        return source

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
        source.delete()
