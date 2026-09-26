"""Where the tests are.

Django discovers tests from the directory it was invoked in. Every app here
lives under `src/`, which manage.py puts on sys.path but does not run from, so
a bare `manage.py test` walked an empty tree and reported success — the worst
possible answer to "did I break anything".
"""
from pathlib import Path

from django.test.runner import DiscoverRunner

SRC = Path(__file__).resolve().parent.parent


class SrcTestRunner(DiscoverRunner):
    def build_suite(self, test_labels=None, **kwargs):
        return super().build_suite(test_labels or [str(SRC)], **kwargs)
