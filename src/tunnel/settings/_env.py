"""
Env-var helpers shared by dev.py / prod.py / base.py.

Every deployment-specific value is required to come from the environment —
populated by loading .env.dev or .env.prod (see load_env_file below) before
`from .base import *` runs. Nothing in the settings modules supplies its own
fallback: a missing key fails loudly at startup instead of silently running
with a value nobody chose. See .env.example for the full list of keys and
what each one is for.
"""
import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent

_MISSING = object()


def load_env_file(filename):
    """Load BASE_DIR/<filename> into the process environment. Call this
    before anything reads env vars — and before `from .base import *`, since
    base.py reads them at import time. `override=False` so a real exported
    env var always wins over the file.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(BASE_DIR / filename, override=False)


def env(key):
    """Required string value. Raises if the key isn't set anywhere —
    including as an explicit blank in the .env file."""
    value = os.environ.get(key, _MISSING)
    if value is _MISSING:
        raise ImproperlyConfigured(
            f"{key} is not set. Add it to .env.dev / .env.prod (see .env.example)."
        )
    return value


def env_optional(key):
    """Required key, but a blank value means 'not configured' -> None."""
    return env(key) or None


def env_bool(key):
    return env(key).strip().lower() == "true"


TRUTHY = ("true", "1", "yes", "on")


def env_flag(key, *, default):
    """Optional boolean, unlike env_bool.

    A missing key falls back instead of raising, which is the whole point: a
    required key cannot be added to a running deployment without every .env
    file *and* the deployed environment gaining it first, or the next boot
    fails. Use this for switches that have to be introduced without a
    coordinated config change — see SINGLE_TENANT_SUBDOMAIN for the same
    reasoning spelled out at its own definition.
    """
    value = os.environ.get(key)
    if value is None:
        return default
    return value.strip().lower() in TRUTHY


def env_int(key):
    return int(env(key))


def env_list(key, separator=","):
    return [item.strip() for item in env(key).split(separator) if item.strip()]
