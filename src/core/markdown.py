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
from functools import lru_cache

from django.utils.safestring import mark_safe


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
        return self.renderToken(tokens, idx, options, env)

    md.add_render_rule('link_open', link_open)
    return md


def render_markdown(text: str) -> str:
    """Markdown to HTML, safe to mark as such because raw HTML is escaped."""
    if not text:
        return ''
    return mark_safe(_renderer().render(text))
