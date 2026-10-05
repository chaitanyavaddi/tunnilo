"""What kind of link was pasted, and whether we will touch it.

Social and review sites are refused here rather than half-supported: they are
live look-ups for a tool, and saving them as knowledge would keep other
people's personal data and break those sites' terms.
"""
import ipaddress
import socket
from urllib.parse import urlparse

from knowledge.engine.errors import IngestError

PAGE, YOUTUBE = 'page', 'youtube'

_YOUTUBE = ('youtube.com', 'youtu.be', 'm.youtube.com')
_SOCIAL = ('linkedin.com', 'instagram.com', 'facebook.com', 'x.com', 'twitter.com',
           'tiktok.com', 'g2.com', 'reddit.com')


def host(url: str) -> str:
    name = (urlparse(url).hostname or '').lower()
    return name[4:] if name.startswith('www.') else name


def _is(name, domains):
    return any(name == d or name.endswith('.' + d) for d in domains)


def classify(url: str) -> str:
    parsed = urlparse((url or '').strip())
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise IngestError('Paste a full web address, starting with https://')
    name = host(url)
    if _is(name, _YOUTUBE):
        return YOUTUBE
    if _is(name, _SOCIAL):
        raise IngestError('Social and review sites are looked up live by tools, '
                          'not saved as knowledge.')
    return PAGE


def require_public(url: str) -> None:
    """For anything this server fetches itself: the address must be public.
    Managed services fetch from their own network, so only fallbacks need this."""
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise IngestError('That link is not a web address.')
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parsed.hostname, None)}
    except socket.gaierror:
        raise IngestError('That address could not be found.')
    for address in addresses:
        if not ipaddress.ip_address(address.split('%')[0]).is_global:
            raise IngestError('That link points at a private address.')
