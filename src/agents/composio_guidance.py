"""Runtime tool-guidance note — appended to the prompt, never the editor.

Assembled skill body (CrewAI SKILL.md) uses clear tags:

  <operation_instructions>…user text…</operation_instructions>
  <tool_guidance>…resolve IDs yourself; missing-tool / search policy…</tool_guidance>

Provider-specific bits (e.g. search helper slug) are optional add-ons when
the operation actually has those tools. The missing-tool / Request tool
access policy is generic and always present.
"""
from __future__ import annotations

import logging
import re

from core.markdown import render_markdown

logger = logging.getLogger(__name__)

INSTRUCTIONS_START = '<operation_instructions>'
INSTRUCTIONS_END = '</operation_instructions>'

GUIDANCE_START = '<tool_guidance>'
GUIDANCE_END = '</tool_guidance>'

GUIDANCE_RE = re.compile(
    r'(?:'
    r'<tool_guidance>.*?</tool_guidance>'
    r'|'
    r'<!--\s*/?(?:tool|composio)-guidance\s*-->'
    r'.*?'
    r'<!--\s*/(?:tool|composio)-guidance\s*-->'
    r')',
    re.DOTALL | re.IGNORECASE,
)
GUIDANCE_HTML_RE = re.compile(
    r'(?:'
    r'<tool_guidance>.*?</tool_guidance>'
    r'|'
    r'(?:<!--\s*/?(?:tool|composio)-guidance\s*-->'
    r'|&lt;!--\s*/?(?:tool|composio)-guidance\s*--&gt;)'
    r'.*?'
    r'(?:<!--\s*/(?:tool|composio)-guidance\s*-->'
    r'|&lt;!--\s*/(?:tool|composio)-guidance\s*--&gt;)'
    r')',
    re.DOTALL | re.IGNORECASE,
)
INSTRUCTIONS_RE = re.compile(
    r'<operation_instructions>\s*(.*?)\s*</operation_instructions>',
    re.DOTALL | re.IGNORECASE,
)

TOOL_NAME = 'Request tool access'
# Literal name on the CrewAI tool list when integration search is enabled.
SEARCH_TOOL = 'COMPOSIO_SEARCH_TOOLS'


def strip_from_skill(operation) -> bool:
    """Remove any previously baked guidance / wrappers from the editor skill."""
    skill = operation.skill
    body = skill.markdown_body or ''
    html = skill.body_html or ''

    new_body = GUIDANCE_RE.sub('', body)
    new_body = INSTRUCTIONS_RE.sub(r'\1', new_body).rstrip()
    if new_body:
        new_body += '\n'

    new_html = GUIDANCE_HTML_RE.sub('', html)
    leftover = (
        'tool-guidance' in new_html.lower()
        or 'tool_guidance' in new_html.lower()
        or 'composio-guidance' in new_html.lower()
        or 'operation_instructions' in new_html.lower()
        or 'Guided steps for tool calls' in new_html
        or 'Using integration tools' in new_html
        or 'Tool guidance' in new_html
    )
    if leftover or new_body != body:
        new_html = render_markdown(new_body) if new_body.strip() else ''

    if new_body == body and new_html == html:
        return False
    skill.markdown_body = new_body
    skill.body_html = new_html
    skill.save(update_fields=['markdown_body', 'body_html', 'updated_at'])
    return True


def refresh(operation) -> bool:
    """Strip baked guidance from the editor skill (no longer writes it back)."""
    return strip_from_skill(operation)


def render_block(results=None, *, enabled_slugs=None, toolkits=None,
                 include_search: bool = True, whole_apps=None) -> str:
    """Tagged tool-guidance block for the assembled skill."""
    del results
    enabled = sorted(enabled_slugs or ())
    apps = sorted(toolkits or ())
    open_apps = sorted(whole_apps or ())
    lines = [
        GUIDANCE_START,
        'The user states intent only. You own the steps: look up whatever',
        'handles, ids, or other API details the tools need. Never ask the',
        'user for provider internals (ids, timestamps, raw keys, API fields).',
        '',
        'Use the tools you have to discover what you need before concluding',
        'you cannot help. If the job needs a capability you cannot find,',
        'that is a missing tool or app — not a reason to quiz the user.',
        '',
        'If you lack a tool the job needs, do **not** stop or invent a',
        'workaround that dumps internals on the user. Call `' + TOOL_NAME + '`',
        'with the missing tool_slug (and a short reason) so we can tell them',
        'to enable it on an operation or send a permission request. Then',
        'relay that next step. Never substitute a different write tool.',
        '',
    ]
    if include_search and apps:
        lines += [
            'Discover the right actions with `' + SEARCH_TOOL + '` using short',
            'English use-case phrases (for example: "edit the last message I',
            'sent someone"). Prefer search over guessing tool names. Follow',
            'the plan with tools you can execute. If search lists a tool as',
            'restricted or missing, call `' + TOOL_NAME + '` with that',
            'tool_slug.',
            '',
            'Apps on this operation: ' + ', '.join(f'`{a}`' for a in apps),
            '',
        ]
    if open_apps:
        lines += [
            'These apps are available in full — search to find current',
            'actions (do not assume a fixed action list): '
            + ', '.join(f'`{a}`' for a in open_apps),
            '',
        ]
    if enabled:
        lines += [
            'Pinned actions (use these when they fit; otherwise search):',
        ]
        for slug in enabled:
            lines.append(f'- `{slug}`')
        lines.append('')
    lines.append(GUIDANCE_END)
    return '\n'.join(lines).rstrip() + '\n'


def append_to_body(operation, body: str) -> str:
    """Assemble tagged skill body: author instructions + tool guidance.

    Guidance is always attached (missing-tool policy). Search / app lists
    are added when this operation has integration toolkits.
    """
    cleaned = GUIDANCE_RE.sub('', body or '')
    cleaned = INSTRUCTIONS_RE.sub(r'\1', cleaned).strip()

    parts = []
    if cleaned:
        parts.append(
            f'{INSTRUCTIONS_START}\n{cleaned}\n{INSTRUCTIONS_END}'
        )

    toolkits, enabled, whole = _operation_tools(operation)
    parts.append(
        render_block(
            enabled_slugs=enabled,
            toolkits=toolkits,
            whole_apps=whole,
            include_search=bool(toolkits),
        ).rstrip()
    )

    return '\n\n'.join(parts) + '\n'


def _operation_tools(operation):
    """Toolkit slugs, pinned action slugs, and whole-app toolkit slugs."""
    from tools.models import Tool

    toolkits, enabled, whole = [], set(), []
    for link in operation.operation_tools.select_related('tool'):
        tool = link.tool
        if tool.kind != Tool.Kind.COMPOSIO:
            continue
        slug = (tool.config or {}).get('toolkit_slug')
        if not slug and tool.slug.startswith('composio-'):
            slug = tool.slug[len('composio-'):]
        if slug and slug not in toolkits:
            toolkits.append(slug)
        if link.action_slugs is None:
            if slug and slug not in whole:
                whole.append(slug)
        elif link.action_slugs:
            enabled.update(link.action_slugs)
    return toolkits, enabled, whole
