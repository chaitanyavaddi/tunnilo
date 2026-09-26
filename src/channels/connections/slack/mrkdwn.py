"""Our markdown, in Slack's dialect.

Agents write ordinary markdown — that is what the app renders and what the
model was asked for. Slack's mrkdwn is a different, older thing: one asterisk
for bold, underscores for italic, no headings, links written `<url|text>`.
Posting our markdown verbatim, which is what used to happen, showed people
`**bold**` and a stray `##`.

Deliberately small. This converts the handful of constructs an agent reply
actually uses; anything cleverer belongs in Block Kit, not in a regex.
https://docs.slack.dev/messaging/formatting-message-text
"""
import re

BOLD    = re.compile(r'\*\*(?=\S)(.+?)(?<=\S)\*\*', re.DOTALL)
ITALIC  = re.compile(r'(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])')
HEADING = re.compile(r'^\s{0,3}#{1,6}\s+(.*?)\s*#*$', re.MULTILINE)
LINK    = re.compile(r'\[([^\]]+)\]\((https?://[^)\s]+)\)')
BULLET  = re.compile(r'^(\s*)[-*+]\s+', re.MULTILINE)
RULE    = re.compile(r'^\s{0,3}(?:---+|\*\*\*+|___+)\s*$', re.MULTILINE)

# Fenced code survives as-is — Slack understands triple backticks — but must
# not have its insides rewritten, so it is lifted out and put back.
FENCE = re.compile(r'```.*?```|`[^`\n]+`', re.DOTALL)

# Bold ends up as a single asterisk, which is exactly what markdown means by
# italic — so a finished bold run would be read again by the italic pass.
# It is parked on this character until every other rule has had its turn.
STRONG = '\x01'
PLACEHOLDER = '\x00'

# Both markers above stand in for something during the conversion, so text
# that already contains them would be read as our own bookkeeping: a literal
# \x00 was enough to duplicate a code span and swallow the words around it.
# Nothing legitimate writes a control character into a chat message, and
# dropping them costs nothing.
SENTINELS = re.compile(f'[{PLACEHOLDER}{STRONG}]')


def to_mrkdwn(text: str) -> str:
    if not text:
        return ''
    kept, body = _lift_code(SENTINELS.sub('', text))
    body = HEADING.sub(rf'{STRONG}\1{STRONG}', body)
    body = BOLD.sub(rf'{STRONG}\1{STRONG}', body)
    body = ITALIC.sub(r'_\1_', body)
    body = LINK.sub(r'<\2|\1>', body)
    body = BULLET.sub(r'\1• ', body)
    body = RULE.sub('', body)
    body = body.replace(STRONG, '*')
    return _drop_code(kept, body).strip()


def _lift_code(text: str):
    kept = []

    def keep(match):
        kept.append(match.group(0))
        return f'{PLACEHOLDER}{len(kept) - 1}{PLACEHOLDER}'

    return kept, FENCE.sub(keep, text)


def _drop_code(kept, text: str) -> str:
    for index, snippet in enumerate(kept):
        text = text.replace(f'{PLACEHOLDER}{index}{PLACEHOLDER}', snippet)
    return text
