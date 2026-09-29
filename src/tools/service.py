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
        """Legacy CrewAI catalogue builtins — retired. Integrations are Composio-only."""
        return []

    @staticmethod
    def enable_catalogue_tool(org, user, entry):
        """No-op: CrewAI catalogue builtins are retired in favour of Composio."""
        return None

    @staticmethod
    def disable_catalogue_tool(org, entry):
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
