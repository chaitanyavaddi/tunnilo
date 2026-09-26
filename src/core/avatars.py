from urllib.parse import quote, urlencode

# The face an agent wears *on another platform*. Not the in-app agent mark:
# every agent in Tunnilo's own UI is the fixed robot on an accent-soft tile
# (primitives/agent_mark.html), because a page listing six agents wants six
# identical marks and one name to read, not six illustrated faces competing.
#
# Slack is the opposite case. Several agents answer in one thread, each
# message is a row, and the avatar is the only thing distinguishing them at a
# glance — so there a per-agent generated face earns its place, and
# chat.postMessage wants a real hosted PNG in icon_url regardless.
#
# DiceBear "Adventurer", recoloured from the library's default skin tones to
# the plum palette so the faces sit in the same temperature as the rest of
# the product rather than reading as stock clip art.
#
# A face follows --color-accent, not --color-primary. Primary is the action
# colour, and at full saturation it makes an avatar shout louder than the one
# filled button on the screen; accent is the tint layer these belong to.
#   skin   = accent lightened   ┐
#   lips   = accent             ├ the accent tone, at four steps
#   tongue = accent darkened    │
#   hair / throat / uvula = primary and primary-hover
#   ink / eyes  = --color-ink
#   sclera / teeth = --color-surface
#   background  = --color-accent-soft, matching the tile it sits on
AGENT_AVATAR_STYLE = "adventurer"
AGENT_AVATAR_PARAMS = {
    "backgroundColor": "f3e6ef",
    "skinColor": "d4aec6",
    "hairColor": "6d3b60",
    "inkColor": "1c1917",
    "eyesColor": "1c1917",
    "scleraColor": "ffffff",
    "lipsColor": "9c5a87",
    "tongueColor": "8a4f78",
    "throatColor": "532b49",
    "uvulaColor": "532b49",
    "teethColor": "ffffff",
    # A sequence, not a comma-joined string. DiceBear validates each
    # detailsVariant against ^[a-z][a-zA-Z0-9]*$, so one parameter holding
    # "birthmark,freckles,mustache" — however it is escaped — is a 400, and a
    # 400 is a broken <img> on every avatar in the app. An array is sent the
    # way a query string sends one: the key repeated.
    "detailsVariant": ("birthmark", "freckles", "mustache"),
}


def _encode(query) -> str:
    """The one place a DiceBear query string is built.

    doseq so a tuple becomes `k=a&k=b`, which is how a query string carries an
    array — and the only form DiceBear's own schema accepts.

    quote_via=quote for %20 rather than urlencode's default '+'. Both are
    legal in a query string, but %20 is the form already proven to work
    against Slack by hand, and this is not the place to be interesting.
    """
    return urlencode(query, doseq=True, quote_via=quote)


def agent_avatar_url(seed, fmt='svg', styled=True):
    """DiceBear avatar URL for a given seed (e.g. an agent's name).

    'svg' for our own <img> rendering (core.templatetags.ui). External
    platforms that fetch and re-serve the image as a profile icon rather
    than rendering it in a browser — Slack's chat.postMessage icon_url,
    e.g. — need fmt='png'; DiceBear caps PNG at 256×256, plenty for an icon.

    `styled=False` drops the brand palette and returns just the seed. The
    face is the same either way — it is generated from the seed — so what is
    lost is the recolouring, at whatever size the platform draws an icon.

    That exists because Slack rejected the styled URL outright with
    `invalid_arguments`: twelve query parameters, 311 characters, and raw
    commas in detailsVariant. A browser does not care and Slack does, and a
    third party that validates a URL we hand it is entitled to.

    DiceBear turned out to be entitled to it as well: it rejects a
    comma-joined detailsVariant with a 400, escaped or not, which is why every
    branded avatar in the app was a broken image while the unstyled Slack one
    was fine. Sequences below are sent as repeated keys.
    """
    query = {"seed": str(seed)}
    if styled:
        query.update(AGENT_AVATAR_PARAMS)
    return f"https://api.dicebear.com/10.x/{AGENT_AVATAR_STYLE}/{fmt}?{_encode(query)}"
