"""One entry point per kind of source, each managed-first with a fallback.

Every function returns `Ingested` or raises IngestError with a message fit to
show a person. A managed call that fails for any reason — down, out of credits,
a page it cannot read — falls through to the fallback before giving up, and
the error a person sees is the managed one's, since that is the path that
normally runs.
"""
import logging

from knowledge.engine import formats, links
from knowledge.engine.errors import IngestError
from knowledge.engine.providers import fallbacks, firecrawl
from knowledge.engine.types import MAX_TEXT_CHARS, Ingested

logger = logging.getLogger(__name__)

MAX_SITE_PAGES = 200


def ingest_file(data: bytes, filename: str) -> Ingested:
    content_type = formats.check_file(filename, data)
    if formats.extension(filename) in formats.TEXT_EXTENSIONS - {'.html'}:
        # Already text: nothing for a parser to add, and nothing to pay for.
        return Ingested(_decode(data)[:MAX_TEXT_CHARS].strip(), '', 'text', 0, 1)
    return _first(
        ('Firecrawl Parse', lambda: firecrawl.parse(data, filename, content_type),
         firecrawl.available()),
        ('anydoc', lambda: fallbacks.anydoc(data, filename), True),
        failure='That file could not be read.')


def ingest_page(url: str) -> Ingested:
    if links.classify(url) == links.YOUTUBE:
        return ingest_youtube(url)
    return _first(
        ('Firecrawl Scrape', lambda: firecrawl.scrape(url), firecrawl.available()),
        ('Jina Reader', lambda: fallbacks.jina(url), True),
        failure='That page could not be read.')


def discover_pages(url: str, *, limit: int = 100, search: str = '') -> list:
    """A site's pages, for a person to choose from before anything is read."""
    links.classify(url)
    if not firecrawl.available():
        raise IngestError('Listing a website\'s pages needs Firecrawl, which is not set up.')
    try:
        return firecrawl.map_site(url, limit=min(limit, MAX_SITE_PAGES), search=search)
    except Exception as error:
        logger.warning('Firecrawl map failed for %s: %s', url, error)
        raise IngestError('That website\'s pages could not be listed.')


def ingest_pages(urls: list) -> Ingested:
    urls = [u for u in urls if u][:MAX_SITE_PAGES]
    if not urls:
        raise IngestError('Pick at least one page.')
    for url in urls:
        links.classify(url)
    if not firecrawl.available():
        raise IngestError('Reading a website needs Firecrawl, which is not set up.')
    result = _first(('Firecrawl batch scrape', lambda: firecrawl.scrape_many(urls), True),
                    failure='Those pages could not be read.')
    if not result.markdown:
        raise IngestError('None of those pages had readable text.')
    return result


def ingest_youtube(url: str) -> Ingested:
    if links.classify(url) != links.YOUTUBE:
        raise IngestError('That is not a YouTube link.')
    return _first(
        ('Firecrawl Agent', lambda: firecrawl.video(url), firecrawl.available()),
        ('Gemini', lambda: fallbacks.gemini_video(url), fallbacks.gemini_available()),
        failure='That video could not be read.')


def _first(*attempts, failure):
    first_error = None
    for name, attempt, enabled in attempts:
        if not enabled:
            continue
        try:
            result = attempt()
        except IngestError as error:
            first_error = first_error or error
            logger.info('%s refused: %s', name, error)
            continue
        except Exception as error:  # a provider's own error types, network, quota
            logger.warning('%s failed: %s', name, error)
            first_error = first_error or IngestError(failure)
            continue
        if result.markdown:
            return result
        first_error = first_error or IngestError(failure)
    raise first_error or IngestError(failure)


def _decode(data: bytes) -> str:
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')

