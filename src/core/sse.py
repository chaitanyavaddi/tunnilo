"""Server-sent-event framing for htmx 4's hx-sse extension.

hx-sse upgrades an ordinary `hx-post`: when the response comes back as
`Content-Type: text/event-stream`, each event is processed the moment it
arrives instead of the body being swapped once at the end. So one POST both
carries the message and streams the reply — no separate GET to reconnect to,
and the view is permission-checked exactly like any other POST.

Every event we send is an `<hx-partial>` envelope naming its own target, and
the form sets `hx-swap="none"`. That's deliberate: a turn updates several
places at once (append a bubble to the log, grow the text inside it, add a
tool chip beside it, clear the composer), and a single primary swap target
can't express that.

The one subtlety is newlines. A `data:` line cannot contain one, and the SSE
spec joins consecutive `data:` lines with `\\n` — so emitting each line of the
fragment as its own `data:` line reproduces the HTML exactly, newlines
included. Collapsing the HTML to one line instead would silently destroy the
line breaks in a reply, which `whitespace-pre-wrap` is relying on.
"""


def event(html, name=None, event_id=None):
    """One SSE event carrying an HTML fragment."""
    lines = []
    if name:
        lines.append(f'event: {name}')
    if event_id is not None:
        lines.append(f'id: {event_id}')
    # A fragment ending in a newline would otherwise emit a trailing empty
    # data: line, which the client joins as a stray "\n".
    for line in html.rstrip('\n').split('\n'):
        lines.append(f'data: {line}')
    return '\n'.join(lines) + '\n\n'


def partial(html, target, swap='beforeend'):
    """An out-of-band fragment addressed to its own target.

    `<hx-partial>` is htmx 4's envelope for exactly this: it carries the
    target and swap style with the content rather than relying on the
    request's own target.

    Attribute values are HTML-escaped: a CSS selector like
    `[data-tool-name="slack_list_all_users"]` must not break the surrounding
    `hx-target="..."` quotes — that truncated the selector, threw in the
    browser, and aborted the whole SSE stream mid-tool-call.
    """
    from django.utils.html import escape
    return event(
        f'<hx-partial hx-target="{escape(target)}" '
        f'hx-swap="{escape(swap)}">{html}</hx-partial>'
    )


def release():
    """Ends the request lifecycle early — hides indicators and re-enables the
    submit button while the stream itself stays open. Without this the
    composer stays disabled until the last byte."""
    return 'event: hx:release\ndata:\n\n'


def comment(text=''):
    """A no-op line. Sent first to push headers out through any buffering
    proxy, so the browser opens the stream immediately rather than after the
    first real event."""
    return f': {text}\n\n'
