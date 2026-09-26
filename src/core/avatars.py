from urllib.parse import quote, urlencode

# DiceBear "Adventurer" style, recolored to the brand palette (accent clay /
# ink navy / bg-sec cream) instead of the library's default skin tones — every
# agent gets a distinct illustrated avatar, generated from its name.
#
# The colours are not arbitrary: each is the brand token it stands in for, or a
# tint/shade of it, so the faces sit in the same temperature as the rest of the
# app rather than reading as stock clip art dropped onto it.
#
# A face follows --brand-soft, not --brand-primary. Primary is the action
# colour, and at full saturation it makes an avatar shout louder than the
# button next to it; soft is the tint layer these belong to.
#   skin   = --brand-soft lightened  ┐
#   lips   = --brand-soft            ├ the soft tone, at four steps
#   tongue = --brand-soft darkened   │
#   hair / throat / uvula = darker still┘
#   ink / eyes                  = --brand-secondary
#   background                  = --soft, so the circle matches the tile it
#                                 sits on (primitives/avatar.html)
#   sclera / teeth              = --brand-background
AGENT_AVATAR_STYLE = "adventurer"
AGENT_AVATAR_PARAMS = {
    "backgroundColor": "f5eae7",
    "skinColor": "dbb9ae",
    "hairColor": "8e6659",
    "inkColor": "101d4a",
    "eyesColor": "101d4a",
    "scleraColor": "f6f2ea",
    "lipsColor": "c58e7c",
    "tongueColor": "b07a68",
    "throatColor": "6d4a3e",
    "uvulaColor": "6d4a3e",
    "teethColor": "f6f2ea",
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


def agent_avatar_params(fmt='svg'):
    """The style and palette with no seed, for client-side URLs that
    interpolate a live-typed seed themselves (the agent editor's preview, and
    renaming a node in the agent tree).

    Encoded here rather than in the template, because a template that builds
    its own query string builds a different one: this used to interpolate the
    parameter dict itself, so every client-side avatar asked DiceBear for
    `?{'backgroundColor': 'f6f2ea', ...}` and got a 400.
    """
    return f'{AGENT_AVATAR_STYLE}/{fmt}?{_encode(AGENT_AVATAR_PARAMS)}'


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
