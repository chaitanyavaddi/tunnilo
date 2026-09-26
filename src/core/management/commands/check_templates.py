"""Catch template mistakes Django itself is happy to render.

Run: ./manage.py check_templates

`{# ... #}` is a single-line construct — Django's tokenizer never matches one
across a newline, so a multi-line `{#` is emitted as literal page text. It
renders, it validates, it passes a template-compiles check, and it shows up as
prose in the middle of the UI. Worse, inside a flex container each leaked
comment becomes a flex item and silently wrecks the layout.

There is no Django system check for this, so it lives here.
"""
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

OPEN_COMMENT = re.compile(r'\{#')


def template_dirs():
    for engine in settings.TEMPLATES:
        for d in engine.get('DIRS', []):
            yield Path(d)


def unterminated_comments(path):
    """Every `{#` with no `#}` before the end of its line."""
    for lineno, line in enumerate(path.read_text().split('\n'), 1):
        for match in OPEN_COMMENT.finditer(line):
            if '#}' not in line[match.start():]:
                yield lineno, line.strip()


class Command(BaseCommand):
    help = "Find multi-line {# #} comments, which Django renders as page text."

    def handle(self, *args, **options):
        findings = []
        checked = 0
        for root in template_dirs():
            for path in sorted(root.rglob('*.html')):
                checked += 1
                for lineno, text in unterminated_comments(path):
                    findings.append((path, lineno, text))

        for path, lineno, text in findings:
            rel = path.relative_to(settings.BASE_DIR)
            self.stderr.write(self.style.ERROR(f'{rel}:{lineno}'))
            self.stderr.write(f'    {text[:100]}')

        if findings:
            self.stderr.write(self.style.ERROR(
                f'\n{len(findings)} multi-line {{# #}} comment(s) in {checked} templates. '
                f'Django renders these as visible text — use {{% comment %}}…{{% endcomment %}} '
                f'or keep the comment on one line.'
            ))
            raise SystemExit(1)

        self.stdout.write(self.style.SUCCESS(
            f'{checked} templates checked, no multi-line {{# #}} comments.'
        ))
