"""The editor writes HTML. An agent reads markdown.

A skill's body is injected verbatim into a prompt, so what a person types has
to arrive at the model as prose rather than as markup. Headings become `#`,
emphasis becomes `*`, lists become `-`, and media becomes nothing at all: an
`<img src="/media/…">` is a file path to a model, which is worse than silence
because it reads as information.

Stdlib HTMLParser rather than a dependency. The input is not the open web, it
is one editor's output — a known, small set of tags — and a converter you can
read in one screen beats a general one you cannot.
"""
from html import unescape
from html.parser import HTMLParser

# What each tag turns into. Anything not here contributes only its text, which
# is the right default: an unknown wrapper should not put punctuation into a
# prompt.
BLOCK = {'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote',
         'ul', 'ol', 'li', 'pre', 'br'}
HEADINGS = {'h1': '# ', 'h2': '## ', 'h3': '### ',
            'h4': '#### ', 'h5': '##### ', 'h6': '###### '}
EMPHASIS = {'strong': '**', 'b': '**', 'em': '*', 'i': '*', 'code': '`'}
# Dropped whole, contents and all: a prompt has no use for them.
SILENT = {'script', 'style', 'video', 'source', 'iframe'}


class _Converter(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._list_stack = []
        self._counters = []
        self._skipping = 0
        self._href = None

    # ── Tags ─────────────────────────────────────────────────────────

    def handle_starttag(self, tag, attrs):
        if tag in SILENT:
            self._skipping += 1
            return
        if self._skipping:
            return
        attributes = dict(attrs)

        if tag in HEADINGS:
            self._break(2)
            self.parts.append(HEADINGS[tag])
        elif tag == 'blockquote':
            self._break(2)
            self.parts.append('> ')
        elif tag in ('ul', 'ol'):
            self._break(2)
            self._list_stack.append(tag)
            self._counters.append(0)
        elif tag == 'li':
            self._break(1)
            # Quill marks every list as <ol> and says which kind it is on the
            # item, so the enclosing tag is not the answer: bullets came out
            # numbered until this read data-list first.
            self.parts.append(self._bullet(attributes.get('data-list')))
        elif tag == 'p' or tag == 'div':
            self._break(2)
        elif tag == 'br':
            self._break(1)
        elif tag in EMPHASIS:
            self.parts.append(EMPHASIS[tag])
        elif tag == 'a':
            self._href = attributes.get('href') or ''
            self.parts.append('[')
        elif tag == 'img':
            # Dropped, but its alt text is a person's own words about the
            # picture and the only part of it a model can use.
            alt = (attributes.get('alt') or '').strip()
            if alt:
                self._break(2)
                self.parts.append(alt)

    def handle_endtag(self, tag):
        if tag in SILENT:
            self._skipping = max(0, self._skipping - 1)
            return
        if self._skipping:
            return
        if tag in EMPHASIS:
            self.parts.append(EMPHASIS[tag])
        elif tag == 'a':
            href = self._href or ''
            self.parts.append(f']({href})' if href else ']')
            self._href = None
        elif tag in ('ul', 'ol'):
            if self._list_stack:
                self._list_stack.pop()
                self._counters.pop()
            self._break(2)
        elif tag in BLOCK:
            self._break(2 if tag not in ('li',) else 1)

    def handle_data(self, data):
        if self._skipping or not data:
            return
        text = data.replace('\r', '')
        if not text.strip() and '\n' in text:
            return
        self.parts.append(text)

    # ── Assembly ─────────────────────────────────────────────────────

    def _bullet(self, kind=None) -> str:
        indent = '  ' * max(0, len(self._list_stack) - 1)
        if kind == 'bullet':
            return f'{indent}- '
        ordered = kind == 'ordered' or (self._list_stack and self._list_stack[-1] == 'ol')
        if ordered and self._counters:
            self._counters[-1] += 1
            return f'{indent}{self._counters[-1]}. '
        return f'{indent}- '

    def _break(self, lines: int) -> None:
        """At most `lines` newlines here, counting what is already there.

        Written as a request rather than an append because the tags overlap:
        `</p><p>` asks for a blank line twice, and honouring both would space
        every paragraph like a poem.
        """
        while self.parts and self.parts[-1].strip() == '' and '\n' in self.parts[-1]:
            self.parts.pop()
        if not self.parts:
            return
        existing = len(self.parts[-1]) - len(self.parts[-1].rstrip('\n'))
        self.parts.append('\n' * max(0, lines - existing))

    def result(self) -> str:
        text = unescape(''.join(self.parts))
        lines = [line.rstrip() for line in text.split('\n')]
        out, blanks = [], 0
        for line in lines:
            blanks = blanks + 1 if not line else 0
            if blanks < 2:
                out.append(line)
        return '\n'.join(out).strip()


class HtmlToMarkdown:
    """What the editor produced, as the text an agent is given."""

    @staticmethod
    def convert(html: str) -> str:
        if not html:
            return ''
        converter = _Converter()
        converter.feed(html)
        converter.close()
        return converter.result()
