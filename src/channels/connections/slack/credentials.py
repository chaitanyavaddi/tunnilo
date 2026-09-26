"""What a Slack connection needs to hold, and how it is stored.

The row keeps one encrypted blob; what belongs *in* that blob is a property of
the platform, not of the model. Telegram needs a bot token and no signing
secret, WhatsApp needs a phone number id and a verify token — a column each
would have meant a migration per medium and a model that only reads as Slack's.
"""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class SlackCredentials:
    """https://docs.slack.dev/authentication"""

    bot_token: str = ''
    signing_secret: str = ''

    @classmethod
    def of(cls, row) -> 'SlackCredentials':
        stored = row.credentials or {}
        return cls(
            bot_token=stored.get('bot_token', ''),
            signing_secret=stored.get('signing_secret', ''),
        )

    def as_stored(self) -> dict:
        return asdict(self)

    @property
    def is_complete(self) -> bool:
        return bool(self.bot_token and self.signing_secret)
