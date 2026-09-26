"""Whether a catalogue entry can actually run here — separate from what it
is (see catalogue.py). `status()` answers "can this run" without importing
or constructing anything: env vars via `os.environ`, optional packages via
`importlib.util.find_spec`, both side-effect free.
"""
import importlib.util
import os

# ponytail: reads django.conf.settings directly (AGENT_TOOLS_ALLOW_WRITES).
# Fine while this catalogue is Django-only; thread it as a parameter into
# status() if engine ever needs to run without Django configured.
from django.conf import settings

# Risk tiers. Anything that isn't read-only needs an explicit opt-in, because
# an org-wide switch means every team's agents get it.
RISK_READ = 'read'        # reads data
RISK_WRITE = 'write'      # creates or modifies something
RISK_EXECUTE = 'execute'  # runs code

# Statuses a card can show.
READY = 'ready'                 # usable right now
NEEDS_CREDENTIAL = 'credential'  # an API key is missing
NEEDS_PACKAGE = 'package'        # an optional python package isn't installed
NEEDS_ROOT = 'root'              # needs AGENT_FILE_TOOL_ROOTS configured
BROKEN_ROOT = 'root_broken'      # configured, but no path is a real directory
RESTRICTED = 'restricted'        # non-read-only and not opted into

STATUS_LABELS = {
    READY: 'Ready to use',
    NEEDS_CREDENTIAL: 'Needs an API key',
    NEEDS_PACKAGE: 'Needs a package installed',
    NEEDS_ROOT: 'Needs a folder configured',
    BROKEN_ROOT: 'Folder not found',
    RESTRICTED: 'Restricted',
}

STATUS_HINTS = {
    NEEDS_CREDENTIAL: 'Set {detail} in the environment, then reload.',
    NEEDS_PACKAGE: 'Install the "{detail}" package on the server.',
    NEEDS_ROOT: 'Set AGENT_FILE_TOOL_ROOTS in settings to a folder agents may read.',
    BROKEN_ROOT: 'AGENT_FILE_TOOL_ROOTS points at something that is not an '
                 'existing folder ({detail}). It must be a directory, not a '
                 'single file.',
    RESTRICTED: 'This tool can {detail} things. Set AGENT_TOOLS_ALLOW_WRITES=true to allow it.',
}


def _package_missing(entry):
    for name in entry.packages:
        try:
            if importlib.util.find_spec(name) is None:
                return name
        except (ImportError, ValueError):
            return name
    return None


def _writes_allowed():
    return bool(getattr(settings, 'AGENT_TOOLS_ALLOW_WRITES', False))


def status(entry):
    """(status, detail) for a catalogue entry — no imports, no construction.

    Order matters: a restricted tool is reported as restricted even if its
    credentials are present, because that is the reason an operator must act.
    """
    if entry.risk != RISK_READ and not _writes_allowed():
        return RESTRICTED, entry.risk

    missing_package = _package_missing(entry)
    if missing_package:
        return NEEDS_PACKAGE, missing_package

    if entry.env_any and not any(os.environ.get(name) for name in entry.env_any):
        return NEEDS_CREDENTIAL, entry.env_any[0]

    if entry.needs_root:
        from engine.crewai_tools.files import configured_roots, usable_roots
        if not usable_roots():
            # Distinguish "never configured" from "configured, but every path
            # is a typo, a file, or missing" — the second is far more
            # confusing to hit, because the operator believes they did it.
            broken = [f'{name} → {path}' for name, path in configured_roots().items()]
            if broken:
                return BROKEN_ROOT, '; '.join(broken)[:200]
            return NEEDS_ROOT, 'AGENT_FILE_TOOL_ROOTS'

    return READY, ''
