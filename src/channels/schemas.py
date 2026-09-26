from dataclasses import dataclass
from django.contrib import messages


@dataclass
class SlackConnectSchema:
    bot_token: str
    signing_secret: str

    @classmethod
    def from_post(cls, request) -> "SlackConnectSchema":
        POST = request.POST
        obj = cls(
            bot_token      = POST.get('bot_token', '').strip(),
            signing_secret = POST.get('signing_secret', '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_bot_token(self) -> bool:
        if not self.bot_token:
            messages.error(self._request, 'Bot token is required')
            return False
        if not self.bot_token.startswith('xoxb-'):
            messages.error(self._request, 'That doesn\'t look like a bot token — it should start with "xoxb-"')
            return False
        return True

    def is_valid_signing_secret(self) -> bool:
        if not self.signing_secret:
            messages.error(self._request, 'Signing secret is required')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_bot_token(),
            self.is_valid_signing_secret(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
