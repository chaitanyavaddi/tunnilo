from dataclasses import dataclass, field

# Generous for a reference document, small enough that one source cannot
# crowd every other one out of an agent's context.
MAX_TEXT_CHARS = 500_000


@dataclass(frozen=True)
class Ingested:
    markdown: str
    title: str = ''
    provider: str = ''      # 'firecrawl', 'anydoc', 'jina', 'gemini'
    credits: int = 0        # what the managed service charged, when it says
    pages: int = 0          # pages parsed or scraped


@dataclass(frozen=True)
class PageLink:
    url: str
    title: str = ''
    description: str = ''


def clip(text: str) -> str:
    return (text or '').strip()[:MAX_TEXT_CHARS]
