"""Token estimates for budgeting context.

These are estimates, deliberately. Exact counting needs the model's own
tokenizer, and there isn't one shared across the providers we support:
tiktoken is OpenAI's and would be confidently wrong about Gemini, while
asking a provider to count costs a network round-trip per turn — for a
number we only use to decide what to trim.

So: ~4 characters per token, the widely-used rule of thumb for English, and
budgets set with enough headroom that being off by 20% doesn't matter. Every
name here says `estimate` so no caller mistakes this for a measurement.

If exactness ever matters (hard context-window limits rather than cost
control), replace this module — nothing else needs to change.
"""

# Average characters per token for English prose. Code and non-Latin scripts
# run denser than this, so the estimate is optimistic for those — hence the
# per-message overhead below and generous budgets.
CHARS_PER_TOKEN = 4

# Every message carries role markers and delimiters on the wire, which no
# character count of the content itself will see.
MESSAGE_OVERHEAD_TOKENS = 4


def estimate_tokens(text) -> int:
    if not text:
        return 0
    return max(1, len(str(text)) // CHARS_PER_TOKEN)


def estimate_message_tokens(message) -> int:
    """A dict with 'content', or anything with a .content attribute."""
    content = (
        message.get('content') if isinstance(message, dict)
        else getattr(message, 'content', '')
    )
    return estimate_tokens(content) + MESSAGE_OVERHEAD_TOKENS


def estimate_messages_tokens(messages) -> int:
    return sum(estimate_message_tokens(m) for m in (messages or ()))
