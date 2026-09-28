from dataclasses import dataclass

from django.contrib import messages


@dataclass
class ChatMessageSchema:
    content: str

    @classmethod
    def from_post(cls, request) -> 'ChatMessageSchema':
        # The composer's textarea is named `message` (<c-components.chat.composer>'s
        # `name` c-var) — this used to read `content`, a key nothing ever
        # posted, so every send validated as empty and silently re-rendered
        # the composer instead of running the turn.
        obj = cls(content=request.POST.get('message', '').strip())
        obj._request = request
        return obj

    def is_valid_content(self) -> bool:
        if not self.content:
            messages.error(self._request, 'Type a message first')
            return False
        if len(self.content) > 10000:
            messages.error(self._request, 'Message is too long (10,000 characters max)')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_content(),
        ]
        return all(results)  # Run ALL validators, not short-circuit
