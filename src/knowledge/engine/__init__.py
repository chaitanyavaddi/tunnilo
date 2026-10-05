"""The knowledge engine: turning a source into markdown an agent can read.

Self-contained on purpose. Nothing in here knows what an org, a team, an agent
or a permission is — it takes bytes or a URL and gives back markdown, a title
and what it cost. Access, storage layout and scope belong to the app around it
(knowledge.service, knowledge.access), and an import-linter contract keeps it
that way, so this package can become its own service without a rewrite.

Managed services do the work (Firecrawl first). Something self-hosted is only
ever the fallback for when the managed path cannot answer.
"""
from knowledge.engine.errors import IngestError
from knowledge.engine.ingest import (
    discover_pages, ingest_file, ingest_page, ingest_pages, ingest_youtube,
)
from knowledge.engine.types import Ingested, PageLink
from knowledge.engine.formats import ACCEPT, MAX_BYTES, check_file, label_of

__all__ = [
    'ACCEPT', 'MAX_BYTES', 'IngestError', 'Ingested', 'PageLink', 'check_file',
    'discover_pages', 'ingest_file', 'ingest_page', 'ingest_pages', 'ingest_youtube',
    'label_of',
]
