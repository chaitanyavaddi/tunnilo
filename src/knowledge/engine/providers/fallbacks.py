"""What runs only when the managed path could not answer.

* anydoc — local document conversion, private and free, no OCR;
* Jina Reader — a second managed reader for a single page;
* Gemini — watches a YouTube video itself (audio and frames).

Each is a fallback, never the first choice: the point of the managed service
is one bill, one set of limits and one place things are fixed.
"""
import os

from knowledge.engine.errors import IngestError
from knowledge.engine.types import Ingested, clip

TIMEOUT = 60


def anydoc(data: bytes, filename: str) -> Ingested:
    import anydoc as converter
    fmt = converter.format_from_extension(os.path.splitext(filename)[1].lstrip('.')) \
        if hasattr(converter, 'format_from_extension') else None
    try:
        markdown = converter.to_markdown_bytes(data, fmt)
    except converter.NeedsOcrError:
        raise IngestError('This file is a scan and needs text recognition, '
                          'which is unavailable right now. Try again later.')
    except converter.UnsupportedError:
        raise IngestError('That file could not be read.')
    return Ingested(clip(markdown), '', 'anydoc', 0, 0)


def jina(url: str) -> Ingested:
    import requests
    response = requests.get('https://r.jina.ai/' + url, timeout=TIMEOUT,
                            headers={'X-Return-Format': 'markdown'})
    if response.status_code >= 400:
        raise IngestError(f'Could not read that page (HTTP {response.status_code}).')
    return Ingested(clip(response.text), '', 'jina', 0, 1)


def gemini_available() -> bool:
    return bool(os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY'))


def gemini_video(url: str) -> Ingested:
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY'))
    response = client.models.generate_content(
        model=os.environ.get('KNOWLEDGE_VIDEO_MODEL', 'gemini-2.5-flash'),
        contents=types.Content(parts=[
            types.Part(file_data=types.FileData(file_uri=url)),
            types.Part(text=(
                'Write this video up as markdown: "## Transcript" with the full '
                'spoken words, then "## What is shown" describing slides, demos, '
                'code and charts with timestamps. Do not summarise the transcript.')),
        ]))
    text = clip(response.text or '')
    if not text:
        raise IngestError('No transcript could be read from that video.')
    return Ingested(text, '', 'gemini', 0, 1)
