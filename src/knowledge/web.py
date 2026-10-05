"""Turning a pasted link into text an agent can read.

One input — a URL — and a router behind it, so a person never chooses a
provider:

* a link to a document (PDF, Word, Excel, CSV, text) is downloaded and run
  through the same extractor as an upload;
* a whole website is crawled through Firecrawl, up to a page limit;
* any other page is read through Firecrawl, or Jina Reader when no Firecrawl
  key is set (free, no key, single pages only);
* YouTube and social networks are refused with the reason. Transcripts have no
  dependable provider yet, and LinkedIn, Instagram and the like are live
  look-ups for a tool — scraping them into stored knowledge keeps other
  people's personal data and breaks those sites' terms.

Only the document path fetches from this server. That makes it the one place
a link could be aimed at something internal, so every hop of it is checked to
resolve to a public address (`_public_url`).
"""
import ipaddress
import os
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests

from knowledge import files

TIMEOUT = 30
MAX_PAGES = 200
CRAWL_WAIT_SECONDS = 600

FIRECRAWL = 'https://api.firecrawl.dev/v2'
JINA = 'https://r.jina.ai/'

DOCUMENT, PAGE, WEBSITE = 'document', 'page', 'website'

_YOUTUBE = ('youtube.com', 'youtu.be')
_SOCIAL = ('linkedin.com', 'instagram.com', 'facebook.com', 'x.com', 'twitter.com',
           'tiktok.com', 'g2.com', 'reddit.com')


class LinkRejected(Exception):
    """Something about the link, said in words fit to show the person."""


@dataclass(frozen=True)
class Fetched:
    text: str
    # Set for a linked document: the bytes, stored in R2 like an upload.
    stored: object = None


def _host(url: str) -> str:
    host = (urlparse(url).hostname or '').lower()
    return host[4:] if host.startswith('www.') else host


def _is(host, domains):
    return any(host == d or host.endswith('.' + d) for d in domains)


def classify(url: str, *, whole_site: bool = False) -> str:
    """Which route a link takes. Raises LinkRejected for ones we refuse."""
    parsed = urlparse((url or '').strip())
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise LinkRejected('Paste a full web address, starting with https://')
    host = _host(url)
    if _is(host, _YOUTUBE):
        raise LinkRejected('YouTube videos are not supported yet.')
    if _is(host, _SOCIAL):
        raise LinkRejected('Social and review sites are looked up live by tools, '
                           'not saved as knowledge.')
    if whole_site:
        return WEBSITE
    if files._extension(parsed.path) in files.KINDS:
        return DOCUMENT
    return PAGE


# ── Fetching ─────────────────────────────────────────────────────────

def fetch(url: str, kind: str, *, org, max_pages: int = 0) -> Fetched:
    if kind == DOCUMENT:
        return _document(url, org)
    if kind == WEBSITE:
        return Fetched(_crawl(url, max_pages or 25))
    return Fetched(_page(url))


def _firecrawl_key():
    return os.environ.get('FIRECRAWL_API_KEY', '').strip()


def _page(url: str) -> str:
    key = _firecrawl_key()
    if key:
        response = requests.post(
            f'{FIRECRAWL}/scrape', timeout=TIMEOUT * 2,
            headers={'Authorization': f'Bearer {key}'},
            json={'url': url, 'formats': ['markdown'], 'onlyMainContent': True})
        _raise_for(response, 'read that page')
        text = (response.json().get('data') or {}).get('markdown') or ''
    else:
        response = requests.get(JINA + url, timeout=TIMEOUT * 2,
                                headers={'X-Return-Format': 'markdown'})
        _raise_for(response, 'read that page')
        text = response.text
    text = text.strip()[:files.MAX_TEXT_CHARS]
    if not text:
        raise LinkRejected('That page had no readable text.')
    return text


def _crawl(url: str, limit: int) -> str:
    key = _firecrawl_key()
    if not key:
        raise LinkRejected('Reading a whole website needs Firecrawl, which is not set up '
                           'on this server. Add a single page instead.')
    headers = {'Authorization': f'Bearer {key}'}
    started = requests.post(
        f'{FIRECRAWL}/crawl', timeout=TIMEOUT, headers=headers,
        json={'url': url, 'limit': min(limit, MAX_PAGES),
              'scrapeOptions': {'formats': ['markdown'], 'onlyMainContent': True}})
    _raise_for(started, 'start reading that website')
    status_url = f"{FIRECRAWL}/crawl/{started.json()['id']}"

    deadline = time.monotonic() + CRAWL_WAIT_SECONDS
    while True:
        response = requests.get(status_url, timeout=TIMEOUT, headers=headers)
        _raise_for(response, 'read that website')
        body = response.json()
        if body.get('status') == 'failed':
            raise LinkRejected('Firecrawl could not read that website.')
        if body.get('status') == 'completed':
            break
        if time.monotonic() > deadline:
            raise LinkRejected('Reading that website took too long. Try a lower page limit.')
        time.sleep(5)

    pages, total = [], 0
    while True:
        for page in body.get('data') or []:
            text = (page.get('markdown') or '').strip()
            if not text:
                continue
            source = (page.get('metadata') or {}).get('sourceURL') or ''
            pages.append(f'# {source}\n\n{text}')
            total += len(text)
        if total >= files.MAX_TEXT_CHARS or not body.get('next'):
            break
        response = requests.get(body['next'], timeout=TIMEOUT, headers=headers)
        _raise_for(response, 'read that website')
        body = response.json()

    text = '\n\n'.join(pages)[:files.MAX_TEXT_CHARS]
    if not text:
        raise LinkRejected('No readable pages were found on that website.')
    return text


def _document(url: str, org) -> Fetched:
    data, name = _download(url)
    upload = _Upload(name, data)
    stored = files.store(org, upload)  # raises FileRejected, a LinkRejected cousin
    return Fetched(stored.text, stored)


class _Upload:
    """Enough of an UploadedFile for files.store."""

    def __init__(self, name, data):
        self.name, self._data = name, data

    def read(self):
        return self._data


def _download(url: str, hops: int = 3):
    """GET with every redirect checked by hand — `allow_redirects` would follow
    a public URL to a private one without asking."""
    for _ in range(hops + 1):
        _public_url(url)
        response = requests.get(url, timeout=TIMEOUT, stream=True, allow_redirects=False)
        if response.is_redirect:
            url = urljoin(url, response.headers.get('Location', ''))
            continue
        _raise_for(response, 'download that document')
        data = b''
        for chunk in response.iter_content(64 * 1024):
            data += chunk
            if len(data) > files.MAX_BYTES:
                raise LinkRejected(f'That document is over {files.MAX_BYTES // (1024 * 1024)} MB.')
        name = os.path.basename(urlparse(url).path) or 'document'
        return data, name
    raise LinkRejected('That link redirects too many times.')


def _public_url(url: str) -> None:
    host = urlparse(url).hostname
    if not host or urlparse(url).scheme not in ('http', 'https'):
        raise LinkRejected('That link is not a web address.')
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        raise LinkRejected('That address could not be found.')
    for address in addresses:
        ip = ipaddress.ip_address(address.split('%')[0])
        if not ip.is_global:
            raise LinkRejected('That link points at a private address.')


def _raise_for(response, doing):
    if response.status_code == 402:
        raise LinkRejected('The web reader is out of credits.')
    if response.status_code == 429:
        raise LinkRejected('The web reader is busy. Try again in a minute.')
    if response.status_code >= 400:
        raise LinkRejected(f'Could not {doing} (HTTP {response.status_code}).')
