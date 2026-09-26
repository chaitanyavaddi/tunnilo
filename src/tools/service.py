from django.utils.text import slugify

from tools.models import Tool


class ToolService:
    @staticmethod
    def get_tools(org):
        return Tool.objects.filter(org=org).order_by('name')

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return Tool.objects.filter(org=org, slug=slugify(name)).exists()

    @staticmethod
    def enabled_slugs(org):
        """Catalogue slugs this org has switched on.

        Intersected with the catalogue on purpose. A builtin row whose slug
        predates the catalogue (or was hand-typed) has no card to light up, so
        counting it would report "1 enabled" against a grid where nothing
        looks enabled.
        """
        from engine.crewai_tools.catalogue import BY_SLUG

        rows = Tool.objects.filter(
            org=org, kind=Tool.Kind.BUILTIN, is_active=True,
        ).values_list('slug', flat=True)
        return [slug for slug in rows if slug in BY_SLUG]

    @staticmethod
    def enable_catalogue_tool(org, user, entry):
        """Create (or reactivate) the org's row for a catalogue capability.

        The slug is the catalogue's, never derived from a typed name — that
        coupling is what made a hand-created builtin silently inert. Name and
        description seed from the catalogue and remain editable afterwards,
        since the description is what drives an agent's tool choice.
        """
        tool, created = Tool.objects.update_or_create(
            org=org, slug=entry.slug,
            defaults={
                'kind': Tool.Kind.BUILTIN,
                'is_active': True,
            },
        )
        if created:
            tool.name = entry.label
            tool.description = entry.blurb
            tool.created_by = user
            tool.save(update_fields=['name', 'description', 'created_by', 'updated_at'])
        return tool

    @staticmethod
    def disable_catalogue_tool(org, entry):
        """Deactivate rather than delete: agents keep their attachment, so
        re-enabling restores the previous wiring instead of silently dropping
        it from every agent that used it."""
        Tool.objects.filter(org=org, slug=entry.slug, kind=Tool.Kind.BUILTIN).update(
            is_active=False,
        )

    @staticmethod
    def create_inline(org, user, name: str, description: str = ''):
        """A tool made from the operation editor, where the need for it came
        up. Custom by default: a builtin has to match a catalogue slug, and
        guessing one from a typed name is how an inert tool gets created."""
        from core.naming import AutoName
        slug = AutoName.unique_slug(
            slugify(name), Tool.objects.filter(org=org).values_list('slug', flat=True))
        return Tool.objects.create(
            org=org, name=name[:200], slug=slug,
            description=(description or '').strip(),
            kind=Tool.Kind.CUSTOM, created_by=user,
        )

    @staticmethod
    def create_tool(org, user, data):
        return Tool.objects.create(
            org=org,
            name=data.name,
            slug=slugify(data.name),
            description=data.description,
            kind=data.kind,
            cacheable=data.cacheable,
            result_as_answer=data.result_as_answer,
            created_by=user,
        )

    @staticmethod
    def update_tool(tool, data):
        tool.name = data.name
        tool.description = data.description
        tool.kind = data.kind
        tool.cacheable = data.cacheable
        tool.result_as_answer = data.result_as_answer
        tool.save(update_fields=['name', 'description', 'kind', 'cacheable', 'result_as_answer', 'updated_at'])
        return tool
