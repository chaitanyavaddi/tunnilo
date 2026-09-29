"""Render agent replies, which arrive as markdown.

## Why html=False is not optional

markdown-it-py's `gfm-like` preset ships with `html: True`, which passes raw
HTML straight through — `<script>alert(1)</script>` in a reply would execute.
That matters more than usual here: a chat is readable by everyone on the
agent's team (see chats.rules), and skills and knowledge sources are free text
that a user can put anything into. So a prompt-injected reply would be stored
XSS against colleagues, not just against its author.

With `html: False` every raw tag is escaped to text. Verified against script
tags, `<img onerror>`, `<iframe>` and `<svg onload>`. Dangerous link protocols
(`javascript:`, `data:`, `vbscript:`) are refused by markdown-it's own link
validator on top of that.

Do not turn `html` back on to get some formatting feature. Enable the specific
markdown-it plugin for it instead.
"""
import re
from functools import lru_cache

from django.utils.safestring import mark_safe


# Bare URLs longer than this get a shortened visible label; href stays full.
_LINK_LABEL_MAX = 48

# `**Subject:** …` style lines the model dumps as one dense paragraph.
_FIELD_LINE = re.compile(r'^\*\*[^*:\n]+:\*\*\s')


def _short_url_label(url: str) -> str:
    """Host + clipped path so a Google Forms URL does not dominate the bubble."""
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    host = parts.netloc or ''
    path = parts.path or ''
    if parts.query:
        path = f'{path}?{parts.query}'
    if parts.fragment:
        path = f'{path}#{parts.fragment}'
    if not host:
        return url if len(url) <= _LINK_LABEL_MAX else url[:_LINK_LABEL_MAX - 1] + '…'
    if len(host) + len(path) <= _LINK_LABEL_MAX:
        return host + path
    keep = max(12, _LINK_LABEL_MAX - len(host) - 1)
    return f'{host}{path[:keep]}…'


def _space_labeled_fields(text: str) -> str:
    """Give each `**Label:**` line its own paragraph so chat CSS can space them.

    Models often emit Subject/Sender/Date/Preview as consecutive lines with no
    blank line. With breaks:True that becomes one <p> of <br>s — readable but
    cramped. A blank line between field lines yields separate paragraphs.
    """
    lines = text.split('\n')
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        stripped = line.strip()
        if not _FIELD_LINE.match(stripped):
            continue
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ''
        if nxt:
            out.append('')
    return '\n'.join(out)


@lru_cache(maxsize=1)
def _renderer():
    """Built once — parser construction is not free and the config is fixed."""
    from markdown_it import MarkdownIt

    md = MarkdownIt('gfm-like', {
        'html': False,      # escape raw HTML — see the module docstring
        'linkify': True,    # bare URLs become links (needs linkify-it-py)
        'breaks': True,     # a single newline is a line break, as in chat
    })

    def link_open(self, tokens, idx, options, env):
        # Replies routinely cite external pages. Opening them in this tab
        # would drop the user out of a conversation that is still streaming,
        # and noopener keeps the target from reaching back into window.opener.
        tokens[idx].attrSet('target', '_blank')
        tokens[idx].attrSet('rel', 'noopener noreferrer')
        href = tokens[idx].attrGet('href') or ''
        # Linkify leaves the full URL as the visible text — shorten that
        # label only (not markdown [text](url) links the model wrote).
        if href and idx + 2 < len(tokens):
            text_tok = tokens[idx + 1]
            close_tok = tokens[idx + 2]
            if (text_tok.type == 'text'
                    and close_tok.type == 'link_close'
                    and text_tok.content == href
                    and len(href) > _LINK_LABEL_MAX):
                text_tok.content = _short_url_label(href)
                tokens[idx].attrSet('title', href)
        return self.renderToken(tokens, idx, options, env)

    md.add_render_rule('link_open', link_open)
    return md


def render_markdown(text: str) -> str:
    """Markdown to HTML, safe to mark as such because raw HTML is escaped."""
    if not text:
        return ''
    return mark_safe(_renderer().render(_space_labeled_fields(text)))
