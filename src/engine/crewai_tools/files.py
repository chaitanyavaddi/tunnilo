"""File tools, confined to roots the operator configured.

## These wrap crewai-tools; they used to reimplement it

An earlier version of this module hand-rolled a sandboxed reader: path
joining, `..` rejection, symlink resolution, extension allowlist, size caps.
`crewai_tools.FileReadTool` already does the containment part, and does it
better — `base_dir` confines runtime paths, `..` and symlinks are resolved
before the check, and it adds windowed reads (`start_line`/`line_count`),
configurable encoding and `max_usage_count`. Keeping a parallel
implementation of security-sensitive path logic was the wrong call, so it's
gone. What remains here is the part CrewAI cannot know about.

## What is still ours, and why it has to be

`FileReadTool(base_dir=...)` assumes the *developer* chooses `base_dir`. In
this application the nearest thing to a developer is a user editing a Tool
row in a browser — so if `base_dir` came from `tool_row.config`, any user who
can edit tools could set it to `/` and read `.env` and `db.sqlite3` through
an agent. The agent picks the path, and the agent's input comes from whoever
is chatting with it.

So the root is chosen from `settings.AGENT_FILE_TOOL_ROOTS`, a mapping only
the operator writes, and a Tool row may only *name* one of its keys. Someone
editing tools picks which allowed folder a tool uses; they cannot invent one.
That containment-of-the-containment is the piece with no upstream equivalent.

Empty `AGENT_FILE_TOOL_ROOTS` (the default) leaves these tools inert.
"""
import os
from functools import lru_cache

# ponytail: reads django.conf.settings directly (AGENT_FILE_TOOL_ROOTS).
# Thread it into configured_roots() as a parameter if engine ever needs to
# run without Django configured.
from django.conf import settings

# Passed through to FileReadTool. Generous enough for a document, small
# enough that one call can't blow the context window or the bill.
DEFAULT_MAX_USAGE = 10


def configured_roots():
    """Whatever the operator wrote, unvalidated."""
    return getattr(settings, 'AGENT_FILE_TOOL_ROOTS', {}) or {}


def usable_roots():
    """Only the configured roots that are real, existing directories.

    Separate from configured_roots() because "somebody set the setting" and
    "the setting points at a folder that exists" are different questions, and
    the catalogue used to conflate them — reporting a file tool as Ready
    whenever the dict was non-empty, even if every path in it was a typo or a
    file. That produced exactly the silent no-op this codebase keeps trying to
    design out: an operator ticks Enable, an agent is handed nothing, and the
    only evidence is a log line.
    """
    usable = {}
    for name, path in configured_roots().items():
        if not path:
            continue
        real = os.path.realpath(path)
        if os.path.isdir(real):
            usable[name] = real
    return usable


def resolve_root(config):
    """The absolute root this tool may read under, or None.

    `config['root']` is a *key* into the operator's mapping, never a path. An
    unknown key yields None, which disables the tool rather than falling back
    to something permissive.
    """
    roots = usable_roots()
    if not roots:
        return None
    name = (config or {}).get('root') or ''
    path = roots.get(name)
    if not path and len(roots) == 1 and not name:
        # A single configured root needs no naming ceremony.
        path = next(iter(roots.values()))
    return path or None


def _labels(tool_row, default_name, default_description):
    """Row-supplied name/description, falling back to sensible defaults.

    The description is what the agent uses to decide when to reach for the
    tool, so an empty one would actively hurt.
    """
    kwargs = {}
    if (tool_row.name or '').strip():
        kwargs['name'] = tool_row.name.strip()
    else:
        kwargs['name'] = default_name
    if (tool_row.description or '').strip():
        kwargs['description'] = tool_row.description.strip()
    else:
        kwargs['description'] = default_description
    return kwargs


def build_read_file(tool_row):
    """Read one text file, confined to the configured root."""
    root = resolve_root(tool_row.config)
    if not root:
        return None

    from crewai_tools import FileReadTool

    config = tool_row.config or {}
    kwargs = _labels(
        tool_row,
        'Read file',
        'Read a text file and return its contents. List the folder first if '
        'you do not know the filename.',
    )
    # base_dir is the containment. It comes from the operator's mapping, never
    # from the row — see the module docstring.
    kwargs['base_dir'] = root
    kwargs['max_usage_count'] = int(config.get('max_usage') or DEFAULT_MAX_USAGE)
    if config.get('encoding'):
        kwargs['encoding'] = config['encoding']
    return FileReadTool(**kwargs)


@lru_cache(maxsize=1)
def _rooted_directory_tool():
    """DirectoryReadTool, taught to accept a root outside the process CWD.

    Upstream's `_run` calls `validate_directory_path(directory)` without a
    `base_dir`, and that argument defaults to `os.getcwd()` — so the shipped
    tool refuses any directory outside the project it happens to be running
    from. That makes it unusable here, where roots are deliberately outside
    the source tree (`/srv/tunnel/handbook`, not `./handbook`).

    The override passes the `base_dir` their own validator already accepts.
    We are supplying a parameter, not reimplementing the check — path
    resolution and containment stay upstream's code.

    Setting CREWAI_TOOLS_ALLOW_UNSAFE_PATHS would also "fix" this and is the
    wrong answer: it disables path validation process-wide for every
    crewai-tools tool, including the SSRF protections on URL fetchers.
    """
    import os as _os

    from crewai_tools import DirectoryReadTool
    from crewai_tools.tools.directory_read_tool.directory_read_tool import (
        validate_directory_path,
    )

    class RootedDirectoryReadTool(DirectoryReadTool):
        def _run(self, **kwargs):
            # The root is pinned at construction and the agent gets the fixed
            # schema, so any `directory` it manages to pass is ignored rather
            # than trusted.
            root = validate_directory_path(self.directory, base_dir=self.directory)
            entries = []
            for current, _dirs, files in _os.walk(root):
                for filename in files:
                    if filename.startswith('.'):
                        continue    # dotfiles are config, not content
                    full = _os.path.join(current, filename)
                    # Don't advertise what can't be opened. A symlink out of
                    # the root is refused on read, so listing it only invites
                    # the agent to try, fail, and narrate the failure.
                    # (os.walk already declines to descend symlinked dirs.)
                    real = _os.path.realpath(full)
                    if real != root and not real.startswith(root + _os.sep):
                        continue
                    entries.append(_os.path.relpath(full, root))
            if not entries:
                return 'This folder contains no readable files.'
            listing = '\n- '.join(sorted(entries))
            return f'File paths: \n- {listing}'

    return RootedDirectoryReadTool


def build_list_files(tool_row):
    """List what's readable, pinned to the configured root.

    Passing `directory` at construction makes DirectoryReadTool swap to its
    fixed schema, so the agent cannot ask for a different directory at
    runtime — the listing is pinned to the root rather than merely validated.
    """
    root = resolve_root(tool_row.config)
    if not root:
        return None

    config = tool_row.config or {}
    kwargs = _labels(
        tool_row,
        'List files',
        'List the files available to read. Use this before reading a file if '
        'you do not know its name.',
    )
    kwargs['directory'] = root
    kwargs['max_usage_count'] = int(config.get('max_usage') or DEFAULT_MAX_USAGE)
    return _rooted_directory_tool()(**kwargs)
