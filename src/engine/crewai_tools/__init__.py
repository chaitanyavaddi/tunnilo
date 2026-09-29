"""Turning Tool rows into things an agent can actually call.

A Tool row is metadata: a name, a description, a `kind` and a `config` blob.
This maps `kind=builtin` + `slug` onto a real crewai-tools instance, using the
curated catalogue in `catalogue.py`. Anything the catalogue doesn't list, or
that isn't usable on this deployment, stays inert — which is the right
default, because handing an agent a tool it can't execute produces one that
announces it used the tool and invents the result.

Two builders are special-cased in `files.py` because they need something
CrewAI can't know: a root folder chosen by the operator rather than by the
user editing the Tool row. Everything else is constructed generically.
"""
import logging

from engine.crewai_tools import catalogue
from engine.crewai_tools.availability import READY, status
from engine.crewai_tools.catalogue import BY_SLUG

logger = logging.getLogger(__name__)

# CrewAI's own guidance: past a handful, tool choice degrades. Better to cut
# the list than let an agent flounder among twenty options.
MAX_TOOLS_PER_AGENT = 5

# Slugs whose construction needs our configuration, not just the class.
SPECIAL_BUILDERS = {}


def _special(slug):
    """Resolved lazily so importing this module never pulls in crewai."""
    if not SPECIAL_BUILDERS:
        from engine.crewai_tools import files
        SPECIAL_BUILDERS.update({
            'read-file': files.build_read_file,
            'list-files': files.build_list_files,
        })
    return SPECIAL_BUILDERS.get(slug)


def available_builtins():
    """For the UI: the whole catalogue with availability. See catalogue.listing."""
    return catalogue.listing()


def build_one(tool_row):
    """One executable tool for a Tool row, or None.

    Never raises. A misconfigured tool must degrade to "this agent has one
    fewer tool", not to a failed conversation.
    """
    entry = BY_SLUG.get(tool_row.slug)
    if entry is None:
        logger.warning('Tool %r is marked builtin but is not in the catalogue', tool_row.slug)
        return None

    state, detail = status(entry)
    if state != READY:
        # Expected whenever a credential or package is missing on this
        # deployment; the Tools page shows the same reason to the operator.
        logger.info('Tool %r unavailable (%s: %s); skipping', tool_row.slug, state, detail)
        return None

    builder = _special(entry.slug)
    if builder is not None:
        try:
            return builder(tool_row)
        except Exception:
            logger.exception('Building tool %r failed', entry.slug)
            return None

    try:
        import crewai_tools

        cls = getattr(crewai_tools, entry.cls, None)
        if cls is None:
            logger.warning('crewai_tools has no %r for slug %r', entry.cls, entry.slug)
            return None
        instance = cls()
    except Exception:
        # Includes tools that turn out to need arguments or a package we
        # thought was present. Catalogue status is a prediction; this is the
        # backstop for when it's wrong.
        logger.exception('Constructing %r for slug %r failed', entry.cls, entry.slug)
        return None

    # A row may override how the tool presents itself to the agent. The
    # description is what drives tool selection, so a considered one is worth
    # honouring; an empty one would actively hurt.
    if (tool_row.name or '').strip():
        instance.name = tool_row.name.strip()
    if (tool_row.description or '').strip():
        instance.description = tool_row.description.strip()
    return instance


def build_tools(tool_rows, agent=None, user=None):
    """Executable tools for the given (already-filtered) Tool rows.

    Composio only — CrewAI catalogue builtins are not wired. `agent` is what
    makes Composio rows resolvable (team policy); left out, nothing is built.
    """
    from tools.models import Tool

    if agent is None:
        return []

    from engine.crewai_tools.composio_provider import build_composio_tools
    rows = [r for r in tool_rows if r.kind == Tool.Kind.COMPOSIO]
    return build_composio_tools(rows, agent, user)
