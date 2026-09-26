"""Create Tool rows for the built-in tools an org can attach to its agents.

    ./manage.py seed_builtin_tools --org tunnel --root handbook

Tool rows are normally created by users, but a builtin has to match a slug the
registry knows (engine.crewai_tools.BUILTINS) — a hand-typed one silently does
nothing. This creates them correctly and is safe to re-run.

The `--root` is a key from settings.AGENT_FILE_TOOL_ROOTS, never a path: see
engine/tools/files.py for why that direction of control matters.
"""
from django.core.management.base import BaseCommand, CommandError

from engine.crewai_tools import BUILTINS
from engine.crewai_tools.files import configured_roots


class Command(BaseCommand):
    help = "Register built-in tools as Tool rows for an organisation."

    def add_arguments(self, parser):
        parser.add_argument('--org', required=True,
                            help='Organisation subdomain.')
        parser.add_argument('--root', default='',
                            help='Key from AGENT_FILE_TOOL_ROOTS for file tools.')
        parser.add_argument('--only', nargs='*', default=None,
                            help=f'Limit to these slugs. Available: {", ".join(BUILTINS)}')

    def handle(self, *args, **options):
        from orgs.models import Organization
        from tools.models import Tool

        try:
            org = Organization.objects.get(subdomain=options['org'])
        except Organization.DoesNotExist:
            raise CommandError(f'No organisation with subdomain {options["org"]!r}')

        roots = configured_roots()
        root = options['root']
        if root and root not in roots:
            raise CommandError(
                f'{root!r} is not in AGENT_FILE_TOOL_ROOTS. '
                f'Configured: {", ".join(roots) or "(none)"}'
            )
        if not roots:
            self.stdout.write(self.style.WARNING(
                'AGENT_FILE_TOOL_ROOTS is empty — the file tools will be created '
                'but stay inert until you configure a root.'
            ))

        wanted = options['only'] or list(BUILTINS)
        for slug in wanted:
            entry = BUILTINS.get(slug)
            if entry is None:
                raise CommandError(f'Unknown builtin {slug!r}')
            _, label, help_text = entry

            config = {'root': root} if root else {}
            tool, created = Tool.objects.update_or_create(
                org=org, slug=slug,
                defaults={
                    'name': label,
                    'description': help_text.split('config:')[0].strip(),
                    'kind': Tool.Kind.BUILTIN,
                    'config': config,
                    'is_active': True,
                },
            )
            verb = 'created' if created else 'updated'
            self.stdout.write(self.style.SUCCESS(
                f'{verb}: {tool.name} ({tool.slug}) config={tool.config}'
            ))

        self.stdout.write(
            'Attach them to an agent under "Tools & resources" in the inspector.'
        )
