"""Finding the passages of a library that answer a question.

`KnowledgeIndex` is the seam a hosted search service (Cloudflare AI Search,
Pinecone) slots into: index a document, forget it, search a given set of
documents. Which documents a search may touch is always decided by the caller
from knowledge.access — an index never decides access itself, so a file whose
scope changes needs no re-indexing.

`LocalIndex` is the built-in backend: keyword scoring over the text already
extracted at upload, computed at query time. Nothing to provision and nothing
to keep in sync, which suits a library of hundreds of documents. A hosted
backend earns its place when libraries grow past that or when meaning-based
matches ("refund window" finding "returns within 30 days") start to matter.
"""
import math
import re
from collections import Counter
from dataclasses import dataclass

from django.conf import settings

CHUNK_CHARS = 1500
CHUNK_OVERLAP = 200

_WORD = re.compile(r'[a-z0-9]+')
# Too common to say anything about which passage answers a question.
_STOP = frozenset('''a an and are as at be by for from has have how i in is it its of on or
that the this to was what when where which who why will with you your do does can'''.split())


@dataclass(frozen=True)
class Passage:
    slug: str
    name: str
    text: str
    score: float


def text_of(source) -> str:
    """What an agent reads of a document: pasted text, or what was extracted."""
    return (source.extracted_text or source.content or '').strip()


def chunks(text: str):
    """Overlapping windows, cut at a paragraph or sentence where one is near."""
    start, size = 0, len(text)
    while start < size:
        end = min(start + CHUNK_CHARS, size)
        if end < size:
            cut = max(text.rfind('\n\n', start, end), text.rfind('. ', start, end))
            if cut > start + CHUNK_CHARS // 2:
                end = cut + 1
        yield text[start:end].strip()
        if end >= size:
            break
        start = max(end - CHUNK_OVERLAP, start + 1)


def _terms(text: str) -> list:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1]


class KnowledgeIndex:
    """The interface. `sources` is always the already-permitted set."""

    def index(self, source) -> None:
        raise NotImplementedError

    def remove(self, source) -> None:
        raise NotImplementedError

    def search(self, sources, question: str, limit: int = 5) -> list:
        raise NotImplementedError


class LocalIndex(KnowledgeIndex):
    """BM25 over chunks of the permitted documents, built per query."""

    K1, B = 1.5, 0.75

    def index(self, source) -> None:
        pass  # the extracted text on the row is the index

    def remove(self, source) -> None:
        pass

    def search(self, sources, question: str, limit: int = 5) -> list:
        wanted = set(_terms(question))
        if not wanted:
            return []

        pieces = []
        for source in sources:
            for piece in chunks(text_of(source)):
                if piece:
                    pieces.append((source, piece, Counter(_terms(piece))))
        if not pieces:
            return []

        average = sum(sum(c.values()) for _, _, c in pieces) / len(pieces) or 1
        holding = {t: sum(1 for _, _, c in pieces if t in c) for t in wanted}
        found = []
        for source, piece, counts in pieces:
            length = sum(counts.values()) or 1
            score = 0.0
            for term in wanted:
                tf = counts.get(term, 0)
                if not tf:
                    continue
                idf = math.log(1 + (len(pieces) - holding[term] + 0.5) / (holding[term] + 0.5))
                score += idf * tf * (self.K1 + 1) / (
                    tf + self.K1 * (1 - self.B + self.B * length / average))
            if score > 0:
                found.append(Passage(source.slug, source.name, piece, score))
        found.sort(key=lambda p: p.score, reverse=True)
        return found[:limit]


def current() -> KnowledgeIndex:
    """The configured backend. Only the local one exists until the hosted
    services have been compared on real documents."""
    backend = getattr(settings, 'KNOWLEDGE_INDEX', 'local')
    if backend != 'local':
        raise ValueError(f'Unknown KNOWLEDGE_INDEX backend: {backend}')
    return LocalIndex()
