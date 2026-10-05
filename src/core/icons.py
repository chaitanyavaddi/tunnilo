"""The icon set, lifted from docs/design/boards/*.dc.html.

Inner SVG markup only — the wrapping <svg> (size, stroke, class) is built by
cotton/primitives/icon.html, so the path data here stays bare.

Every board declares the same `svg.i` rule:

    svg.i { width:15px; height:15px; fill:none; stroke:currentColor;
            stroke-width:1.6; stroke-linecap:round; stroke-linejoin:round }

which is why these are a 20x20 viewBox at stroke-width 1.6 and not the
24x24 / stroke-2 Lucide set the old UI used. The two cannot be mixed: the
same glyph at stroke 2 in a 24 box reads noticeably heavier beside these, and
the boards are the spec.

Names are what the boards' own aria-labels and adjacent text call them, so
`<c-primitives.icon name="routines" />` is the icon on the Routines nav row.
"""

ICONS = {
    # ── Rail and shell ───────────────────────────────────────────────
    'plus':        '<path d="M10 4v12M4 10h12"/>',
    'whats-new':   '<rect x="3" y="8" width="14" height="9" rx="1.5"/>'
                   '<path d="M2.5 5.5h15v2.5h-15zM10 5.5V17M10 5.5C9 3 6 2.5 6 4.5c0 1 1.5 1 4 1zM10 5.5c1-2.5 4-3 4-1 0 1-1.5 1-4 1z"/>',
    'bell':        '<path d="M5 14V9a5 5 0 0 1 10 0v5l1.5 2h-13zM8 18h4"/>',
    'moon':        '<path d="M16 12.5A6.5 6.5 0 0 1 7.5 4a6.5 6.5 0 1 0 8.5 8.5z"/>',
    'help':        '<circle cx="10" cy="10" r="7"/><path d="M8 8a2 2 0 1 1 2.8 1.8c-.5.3-.8.7-.8 1.2v.5M10 14h.01"/>',
    # Gear — the boards drew a sunburst for Settings, which reads as a theme
    # toggle next to Dark mode. A cog is what people expect above the avatar.
    'settings':    '<path d="M8.6 2.8h2.8l.4 2 1.6.9 1.9-.7 1.4 2.4-1.5 1.4v1.8l1.5 1.4-1.4 2.4-1.9-.7-1.6.9-.4 2H8.6l-.4-2-1.6-.9-1.9.7-1.4-2.4 1.5-1.4V9.2L3.3 7.8l1.4-2.4 1.9.7 1.6-.9z"/>'
                   '<circle cx="10" cy="10" r="2.4"/>',
    'panel-left':  '<rect x="3" y="3" width="14" height="14" rx="2"/><path d="M8 3v14"/>',

    # ── Sidebar nav ──────────────────────────────────────────────────
    'home':        '<path d="M3 10l7-6 7 6v7a1 1 0 0 1-1 1h-4v-5H8v5H4a1 1 0 0 1-1-1z"/>',
    # Also the editor toolbar's bulleted list — one glyph, two jobs, as drawn.
    'tasks':       '<path d="M8 5h9M8 10h9M8 15h9M3 5l1 1 2-2M3 10l1 1 2-2M3 15l1 1 2-2"/>',
    'routines':    '<path d="M4 8h11l-3-3M16 12H5l3 3"/>',
    'library':     '<path d="M4 3v14M8 3v14M12 4l4 13"/>',
    'folder':      '<path d="M2 5a1 1 0 0 1 1-1h4l2 2h8a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z"/>',

    # ── Chevrons ─────────────────────────────────────────────────────
    # Only 'down' is drawn on the boards; the other three are the same
    # geometry rotated, written out rather than CSS-rotated so a caller can
    # name the direction it means.
    'chevron-down':  '<path d="M6 8l4 4 4-4"/>',
    'chevron-up':    '<path d="M6 12l4-4 4 4"/>',
    'chevron-left':  '<path d="M12 6l-4 4 4 4"/>',
    'chevron-right': '<path d="M8 6l4 4-4 4"/>',

    # ── Entities ─────────────────────────────────────────────────────
    'bot':         '<rect x="4" y="6" width="12" height="10" rx="2"/><path d="M10 3v3M8 11v1M12 11v1"/>',
    'operations':  '<path d="M2 4h5a3 3 0 0 1 3 3v10a2 2 0 0 0-2-2H2zM18 4h-5a3 3 0 0 0-3 3v10a2 2 0 0 1 2-2h6z"/>',
    'user':        '<circle cx="10" cy="7" r="3"/><path d="M4 17c0-3 2.7-5 6-5s6 2 6 5"/>',
    'users':       '<circle cx="8" cy="7" r="3"/><path d="M2 17c0-3 3-5 6-5s6 2 6 5M14 4a3 3 0 0 1 0 6"/>',
    'tool':        '<path d="M14.5 3.5a4 4 0 0 0-5 5L4 14l2 2 5.5-5.5a4 4 0 0 0 5-5l-2.5 2.5-2-2z"/>',
    'key':         '<circle cx="7" cy="12" r="3.5"/><path d="M9.5 9.5L16 3M13 6l2 2"/>',
    # Slack's own channel sigil — "Answers in #content".
    'hash':        '<path d="M8 3L6 17M14 3l-2 14M3.5 7.5h13M3 12.5h13"/>',
    'package':     '<path d="M10 3l7 4-7 4-7-4zM3 11l7 4 7-4"/>',
    'file':        '<path d="M5 3h7l3 3v11H5z"/><path d="M12 3v3h3"/>',
    'file-text':   '<path d="M5 3h8l3 3v11H5z"/><path d="M8 9h6M8 12h6"/>',

    # ── Properties ───────────────────────────────────────────────────
    'tag':         '<path d="M4 4h6l6 6-6 6-6-6z"/><circle cx="7.5" cy="7.5" r="1"/>',
    'align-left':  '<path d="M4 6h12M4 10h12M4 14h7"/>',
    'target':      '<circle cx="10" cy="10" r="7"/><circle cx="10" cy="10" r="3"/>',
    'lock':        '<rect x="4" y="9" width="12" height="8" rx="2"/><path d="M7 9V6a3 3 0 0 1 6 0v3"/>',
    'calendar':    '<rect x="3" y="4" width="14" height="13" rx="2"/><path d="M3 8h14M7 2v3M13 2v3"/>',
    'clock':       '<circle cx="10" cy="10" r="7"/><path d="M10 6v4l3 2"/>',
    'globe':       '<circle cx="10" cy="10" r="7"/><path d="M3 10h14M10 3c2 2 3 4.5 3 7s-1 5-3 7c-2-2-3-4.5-3-7s1-5 3-7z"/>',
    'grid':        '<path d="M7 3v14M13 3v14M3 7h14M3 13h14"/>',
    'flag':        '<path d="M5 17V3M5 4h10l-2 3.5L15 11H5"/>',

    # ── Chat and composer ────────────────────────────────────────────
    'message':        '<path d="M4 4h12a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H9l-4 3v-3H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z"/>',
    'message-square': '<path d="M4 5h12v8H9l-4 3v-3H4z"/>',
    'at-sign':        '<circle cx="10" cy="10" r="3"/><path d="M13 10v1.5a2 2 0 0 0 4 0V10a7 7 0 1 0-3 5.7"/>',
    'send':           '<path d="M3 10l14-6-5 14-2-6z"/>',
    'paperclip':      '<path d="M14 9l-5 5a3 3 0 0 1-4-4l6-6a2 2 0 0 1 3 3l-6 6a1 1 0 0 1-1.5-1.5L11 7"/>',
    'image':          '<rect x="3" y="4" width="14" height="12" rx="2"/><path d="M3 13l4-4 4 4 2-2 4 4"/>',

    # ── Actions ──────────────────────────────────────────────────────
    'search':         '<circle cx="9" cy="9" r="5.5"/><path d="M13 13l4 4"/>',
    'pencil':         '<path d="M4 16l1-4 8-8 3 3-8 8zM12 5l3 3"/>',
    'eye':            '<path d="M1.7 10s3.3-5.5 8.3-5.5S18.3 10 18.3 10s-3.3 5.5-8.3 5.5S1.7 10 1.7 10z"/>'
                      '<circle cx="10" cy="10" r="2.5"/>',
    'trash':          '<path d="M4 6h12M8 6V4h4v2M6 6l1 11h6l1-11"/>',
    'download':       '<path d="M10 3v10M6 9l4 4 4-4M4 16h12"/>',
    'play':           '<rect x="3" y="5" width="14" height="10" rx="2.5"/><path d="M8.5 8v4l3.5-2z"/>',
    'upload':         '<path d="M10 13V3M6 7l4-4 4 4M4 16h12"/>',
    'x':              '<path d="M5 5l10 10M15 5L5 15"/>',
    'check':          '<path d="M4 10.5l4 4 8-9"/>',
    'play-circle':    '<circle cx="10" cy="10" r="7"/><path d="M8.5 7l4 3-4 3z"/>',
    'arrow-down':     '<path d="M10 4v12M5 11l5 5 5-5"/>',
    'dots-vertical':  '<circle cx="10" cy="5" r="1.2" fill="currentColor"/>'
                      '<circle cx="10" cy="10" r="1.2" fill="currentColor"/>'
                      '<circle cx="10" cy="15" r="1.2" fill="currentColor"/>',
    'grip-vertical':  '<circle cx="7" cy="5" r="1.2" fill="currentColor"/>'
                      '<circle cx="13" cy="5" r="1.2" fill="currentColor"/>'
                      '<circle cx="7" cy="10" r="1.2" fill="currentColor"/>'
                      '<circle cx="13" cy="10" r="1.2" fill="currentColor"/>'
                      '<circle cx="7" cy="15" r="1.2" fill="currentColor"/>'
                      '<circle cx="13" cy="15" r="1.2" fill="currentColor"/>',

    # ── Ivory and status ─────────────────────────────────────────────
    # DECISIONS section 9: the ivory surfaces are marked with a sparkle. The
    # single star is the plain one (the Model row, a brand pill); the double
    # is "Tunnilo wrote this" — Help write instructions, coordination notes.
    'sparkle':     '<path d="M10 3l1.6 4.4L16 9l-4.4 1.6L10 15l-1.6-4.4L4 9l4.4-1.6z"/>',
    'sparkles':    '<path d="M10 3l1.6 4.4L16 9l-4.4 1.6L10 15l-1.6-4.4L4 9l4.4-1.6zM16 14l.7 1.8 1.8.7-1.8.7L16 19l-.7-1.8-1.8-.7 1.8-.7z"/>',
    'zap':         '<path d="M11 2L4 11h5l-1 7 7-9h-5z"/>',
    # ── Not on any board ─────────────────────────────────────────────
    # Two glyphs the boards never needed because they cover the app, not the
    # way into it or the states it fails in. Drawn in the same 20x20 / 1.6
    # geometry so they do not read as imported from somewhere else.
    #
    # 'alert' is the amber "wrong or blocked" state; same family as 'help'.
    # 'eye' is the password reveal on the signed-out pages.
    'alert':       '<circle cx="10" cy="10" r="7"/><path d="M10 6v4.5M10 13.5h.01"/>',
    'link':        '<path d="M8.5 11.5a3 3 0 0 0 4.2 0l2.8-2.8a3 3 0 0 0-4.2-4.2l-1 1"/><path d="M11.5 8.5a3 3 0 0 0-4.2 0l-2.8 2.8a3 3 0 0 0 4.2 4.2l1-1"/>',
    'eye':         '<path d="M2 10s3-5 8-5 8 5 8 5-3 5-8 5-8-5-8-5z"/><circle cx="10" cy="10" r="2.5"/>',

    # The org console, from docs/design/pb/*.dc.html. 'plug' is Integrations
    # and is the same glyph on the rail, the sidebar and the page header, so
    # the three read as one place.
    'plug':        '<path d="M7 3v4M13 3v4M5 7h10v3a5 5 0 0 1-10 0zM10 15v2"/>',
    'shield':      '<path d="M10 3l6 2v5c0 4-3 6.5-6 7-3-.5-6-3-6-7V5z"/>',
    'log':         '<path d="M5 4h10M5 8h10M5 12h6M5 16h6"/>',
    'card':        '<rect x="3" y="5" width="14" height="10" rx="2"/><path d="M3 9h14"/>',
    'building':    '<rect x="4" y="3" width="12" height="14" rx="1.5"/><path d="M8 7h1M11 7h1M8 10h1M11 10h1M9 17v-3h2v3"/>',
    'squares':     '<rect x="3" y="3" width="6" height="6" rx="1.5"/><rect x="11" y="3" width="6" height="6" rx="1.5"/><rect x="3" y="11" width="6" height="6" rx="1.5"/><rect x="11" y="11" width="6" height="6" rx="1.5"/>',
    'warning':     '<path d="M10 3l8 14H2z"/><path d="M10 8v4M10 14.5v.01"/>',
    'mail':        '<rect x="3" y="5" width="14" height="10" rx="2"/><path d="M3 7l7 5 7-5"/>',
    'sign-out':    '<path d="M12 6V4H4v12h8v-2M9 10h8M14 7l3 3-3 3"/>',
    'book':        '<path d="M4 4h5a2 2 0 0 1 2 2v10a1.5 1.5 0 0 0-1.5-1.5H4zM16 4h-3a2 2 0 0 0-2 2v10a1.5 1.5 0 0 1 1.5-1.5H16z"/>',
    'sliders':     '<path d="M3 6h9M15 6h2M3 14h2M8 14h9"/><circle cx="13.5" cy="6" r="1.8"/><circle cx="6.5" cy="14" r="1.8"/>',
}


def icon_names():
    """Every name, sorted — what pages/ui/gallery.html enumerates."""
    return sorted(ICONS)
