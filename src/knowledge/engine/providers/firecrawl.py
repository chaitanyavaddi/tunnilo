"""Firecrawl — the managed service everything goes through first.

Parse for uploaded files (documents and images, OCR included), Scrape for a
page, Map to list a site's pages, batch Scrape for the pages someone picked,
and Agent for what nothing else reads (a YouTube video's words and pictures).
"""
import os

from knowledge.engine.errors import IngestError
from knowledge.engine.types import Ingested, PageLink, clip

PROVIDER = 'firecrawl'

# Batch scrapes and the agent are polled by the SDK; these bound how long a
# background job waits before giving up and saying so.
BATCH_WAIT_SECONDS = 900
AGENT_WAIT_SECONDS = 600
# A cap on what one video may spend. Firecrawl prices the agent by effort.
AGENT_MAX_CREDITS = int(os.environ.get('FIRECRAWL_AGENT_MAX_CREDITS', '150'))


def available() -> bool:
    return bool(_key())


def _key():
    return os.environ.get('FIRECRAWL_API_KEY', '').strip()


def _client():
    from firecrawl import Firecrawl
    return Firecrawl(api_key=_key())


def _credits(document) -> int:
    meta = getattr(document, 'metadata', None)
    return int(getattr(meta, 'credits_used', 0) or 0)


def _title(document) -> str:
    meta = getattr(document, 'metadata', None)
    return (getattr(meta, 'title', '') or '').strip()


def parse(data: bytes, filename: str, content_type: str) -> Ingested:
    document = _client().parse(data, filename=filename, content_type=content_type)
    meta = getattr(document, 'metadata', None)
    return Ingested(clip(document.markdown), _title(document), PROVIDER,
                    _credits(document), int(getattr(meta, 'num_pages', 0) or 1))


def scrape(url: str) -> Ingested:
    document = _client().scrape(url, formats=['markdown'], only_main_content=True)
    return Ingested(clip(document.markdown), _title(document), PROVIDER, _credits(document), 1)


def map_site(url: str, *, limit: int = 100, search: str = '') -> list:
    result = _client().map(url, limit=limit, search=search or None)
    links = getattr(result, 'links', result) or []
    found = []
    for link in links:
        if isinstance(link, str):
            found.append(PageLink(link))
        else:
            found.append(PageLink(link.url, getattr(link, 'title', '') or '',
                                  getattr(link, 'description', '') or ''))
    return found


def scrape_many(urls: list) -> Ingested:
    """Pages someone picked from a site, joined into one document with each
    page's address as its heading, so a passage can be traced to its page."""
    job = _client().batch_scrape(urls, formats=['markdown'], only_main_content=True,
                                 wait_timeout=BATCH_WAIT_SECONDS)
    if getattr(job, 'status', 'completed') == 'failed':
        raise IngestError('Firecrawl could not read those pages.')
    parts, credits, pages = [], 0, 0
    for document in getattr(job, 'data', None) or []:
        text = (document.markdown or '').strip()
        if not text:
            continue
        meta = getattr(document, 'metadata', None)
        address = getattr(meta, 'source_url', None) or getattr(meta, 'url', '') or ''
        parts.append(f'# {address}\n\n{text}' if address else text)
        credits += _credits(document)
        pages += 1
    credits = credits or int(getattr(job, 'credits_used', 0) or 0)
    return Ingested(clip('\n\n'.join(parts)), '', PROVIDER, credits, pages)


_VIDEO_PROMPT = (
    'Watch this YouTube video. Return its full spoken transcript, word for word '
    'as far as possible, and describe what is shown on screen — slides, demos, '
    'code, charts — with timestamps where they help. Do not summarise the '
    'transcript.'
)

_VIDEO_SCHEMA = {
    'type': 'object',
    'properties': {
        'title': {'type': 'string'},
        'channel': {'type': 'string'},
        'transcript': {'type': 'string'},
        'visual_notes': {'type': 'string'},
    },
    'required': ['transcript'],
}


def video(url: str) -> Ingested:
    result = _client().agent(
        urls=[url], prompt=_VIDEO_PROMPT, schema=_VIDEO_SCHEMA,
        strict_constrain_to_urls=True, effort='low',
        max_credits=AGENT_MAX_CREDITS, timeout=AGENT_WAIT_SECONDS)
    if getattr(result, 'status', 'completed') != 'completed':
        raise IngestError('Firecrawl could not watch that video.')
    data = getattr(result, 'data', None) or {}
    if not isinstance(data, dict) or not (data.get('transcript') or '').strip():
        raise IngestError('No transcript could be read from that video.')
    return Ingested(_video_markdown(data), (data.get('title') or '').strip(), PROVIDER,
                    int(getattr(result, 'credits_used', 0) or 0), 1)


def _video_markdown(data: dict) -> str:
    parts = []
    if data.get('title'):
        parts.append(f"# {data['title'].strip()}")
    if data.get('channel'):
        parts.append(f"Channel: {data['channel'].strip()}")
    parts.append('## Transcript\n\n' + data['transcript'].strip())
    if (data.get('visual_notes') or '').strip():
        parts.append('## What is shown\n\n' + data['visual_notes'].strip())
    return clip('\n\n'.join(parts))
