"""The catalogue of capabilities an organisation can switch on.

## Why this is a curated list and not `dir(crewai_tools)`

crewai-tools exports 106 tool classes. Enumerating them automatically is
tempting and wrong, for three measured reasons:

1. **Some prompt on stdin.** Constructing `EXASearchTool`, `TavilySearchTool`,
   `FirecrawlScrapeWebsiteTool` and others prints
   `You are missing the 'x' package. Would you like to install it? [y/N]:`
   and *waits for input*. Inside a web worker that blocks the thread forever
   on a stdin that will never arrive. So nothing here may be constructed to
   find out whether it works — availability is derived from metadata only.
2. **Only 26 of the 106 construct with no arguments.** The rest need
   credentials, required constructor arguments, or optional packages.
3. **Some are destructive.** `FileWriterTool`, `S3WriterTool` and the sandbox
   exec tools can write or run code. Enabling one org-wide, where the docs
   phrase it as "any team can use it", is not something to inherit from an
   auto-generated list.

Adding a capability is one `Entry` below. That is deliberately a code change:
each one is an assertion that somebody checked what it does.

## Availability

Whether a given entry can actually run here — env vars, optional packages,
file roots — is a separate concern, in availability.py. This file is pure
data: no os, no importlib, no Django.
"""
from dataclasses import dataclass

from engine.crewai_tools.availability import (
    READY, RISK_EXECUTE, RISK_READ, RISK_WRITE, STATUS_HINTS, STATUS_LABELS, status,
)

# Categories, in the order the page shows them.
CATEGORIES = [
    ('file',      'Files & documents', 'file-text'),
    ('web',       'Web & scraping',    'globe'),
    ('search',    'Search & research', 'search'),
    ('data',      'Data & databases',  'library'),
    ('ai',        'AI & vision',       'sparkle'),
    ('cloud',     'Cloud & storage',   'upload'),
    ('code',      'Code & sandboxes',  'terminal'),
    ('utility',   'Utilities',         'wrench'),
]
CATEGORY_LABELS = {key: label for key, label, _ in CATEGORIES}
CATEGORY_ICONS = {key: icon for key, _, icon in CATEGORIES}


@dataclass(frozen=True)
class Entry:
    slug: str                 # our stable id; what a Tool row stores
    cls: str                  # class name in crewai_tools
    label: str
    blurb: str                # our words — the catalogue card's description
    category: str
    risk: str = RISK_READ
    # Any ONE of these env vars satisfies the credential requirement.
    env_any: tuple = ()
    # Optional python packages the tool imports at construction.
    packages: tuple = ()
    # Needs configuration from us beyond a credential (a file root, say).
    needs_root: bool = False
    notes: str = ''


CATALOGUE = [
    # ── Files & documents ────────────────────────────────────────────
    Entry('read-file', 'FileReadTool', 'Read file',
          'Read a text file from a folder your administrator has allowed. '
          'Supports reading a window of lines from large files.',
          'file', needs_root=True),
    Entry('list-files', 'DirectoryReadTool', 'List files',
          'List everything an agent is allowed to read, so it can find a '
          'document by name before opening it.',
          'file', needs_root=True),
    Entry('compress-files', 'FileCompressorTool', 'Compress files',
          'Create a zip archive from files in an allowed folder.',
          'file', risk=RISK_WRITE, needs_root=True),
    Entry('write-file', 'FileWriterTool', 'Write file',
          'Create or overwrite a file. Agents can change data on disk with '
          'this — enable only where that is intended.',
          'file', risk=RISK_WRITE, needs_root=True),
    Entry('ocr', 'OCRTool', 'Read text from images',
          'Extract text from an image or scanned page.',
          'file', env_any=('OPENAI_API_KEY',)),

    # ── Web & scraping ───────────────────────────────────────────────
    Entry('scrape-website', 'ScrapeWebsiteTool', 'Read a web page',
          'Fetch a public web page and return its text, so an agent can '
          'cite a source rather than recall one.',
          'web'),
    Entry('scrape-element', 'ScrapeElementFromWebsiteTool', 'Read part of a page',
          'Fetch one CSS-selected region of a page instead of the whole thing.',
          'web'),
    Entry('read-url', 'URLReadTool', 'Read a URL',
          'Fetch the contents of any URL, including files and API responses.',
          'web'),
    Entry('jina-scrape', 'JinaScrapeWebsiteTool', 'Read a page via Jina',
          'Cleaner extraction for pages that fight ordinary scraping.',
          'web', env_any=('JINA_API_KEY',)),
    Entry('firecrawl-scrape', 'FirecrawlScrapeWebsiteTool', 'Firecrawl scrape',
          'Managed scraping that handles JavaScript-rendered pages.',
          'web', env_any=('FIRECRAWL_API_KEY',), packages=('firecrawl',)),
    Entry('selenium-scrape', 'SeleniumScrapingTool', 'Browser scraping',
          'Drive a real browser for pages that need interaction to render.',
          'web', packages=('selenium', 'webdriver_manager')),

    # ── Search & research ────────────────────────────────────────────
    Entry('serper-search', 'SerperDevTool', 'Web search',
          'Search the web and return ranked results with links. The usual '
          'starting point for an agent that needs current information.',
          'search', env_any=('SERPER_API_KEY',)),
    Entry('serper-scrape', 'SerperScrapeWebsiteTool', 'Search and read',
          'Search, then pull the full text of a result in one step.',
          'search', env_any=('SERPER_API_KEY',)),
    Entry('brave-search', 'BraveSearchTool', 'Brave search',
          'Web search through the Brave API.',
          'search', env_any=('BRAVE_API_KEY',)),
    Entry('tavily-search', 'TavilySearchTool', 'Tavily search',
          'Search tuned for AI agents, returning summarised results.',
          'search', env_any=('TAVILY_API_KEY',), packages=('tavily',)),
    Entry('exa-search', 'EXASearchTool', 'Exa search',
          'Meaning-based web search rather than keyword matching.',
          'search', env_any=('EXA_API_KEY',), packages=('exa_py',)),
    Entry('arxiv', 'ArxivPaperTool', 'Search arXiv',
          'Find and download research papers from arXiv. No key needed.',
          'search'),
    Entry('parallel-search', 'ParallelSearchTool', 'Parallel search',
          'Run several web searches at once and merge the results.',
          'search', env_any=('PARALLEL_API_KEY',)),

    # ── Data & databases ─────────────────────────────────────────────
    Entry('pg-search', 'PGSearchTool', 'Search Postgres',
          'Semantic search across a PostgreSQL table.',
          'data', env_any=('DATABASE_URL',)),
    Entry('mysql-search', 'MySQLSearchTool', 'Search MySQL',
          'Semantic search across a MySQL table.',
          'data'),
    Entry('snowflake', 'SnowflakeSearchTool', 'Query Snowflake',
          'Run queries against a Snowflake warehouse.',
          'data', packages=('snowflake',)),
    Entry('qdrant-search', 'QdrantVectorSearchTool', 'Search Qdrant',
          'Vector search over a Qdrant collection.',
          'data', packages=('qdrant_client',)),
    Entry('weaviate-search', 'WeaviateVectorSearchTool', 'Search Weaviate',
          'Vector search over a Weaviate collection.',
          'data', packages=('weaviate',)),
    Entry('csv-search', 'CSVSearchTool', 'Search a CSV',
          'Semantic search inside a CSV file.',
          'data', needs_root=True),
    Entry('json-search', 'JSONSearchTool', 'Search JSON',
          'Semantic search inside a JSON document.',
          'data', needs_root=True),
    Entry('pdf-search', 'PDFSearchTool', 'Search a PDF',
          'Semantic search inside a PDF, for long documents an agent should '
          'not read end to end.',
          'data', needs_root=True),
    Entry('docx-search', 'DOCXSearchTool', 'Search a Word document',
          'Semantic search inside a .docx file.',
          'data', needs_root=True),

    # ── AI & vision ──────────────────────────────────────────────────
    Entry('vision', 'VisionTool', 'Describe an image',
          'Look at an image and describe or extract what it contains.',
          'ai', env_any=('OPENAI_API_KEY',)),
    Entry('dalle', 'DallETool', 'Generate an image',
          'Create an image from a text description.',
          'ai', risk=RISK_WRITE, env_any=('OPENAI_API_KEY',)),
    Entry('rag', 'RagTool', 'Search knowledge',
          'Retrieval over a knowledge base the agent has been given.',
          'ai'),

    # ── Cloud & storage ──────────────────────────────────────────────
    Entry('s3-read', 'S3ReaderTool', 'Read from S3',
          'Read a file from an Amazon S3 bucket.',
          'cloud', env_any=('AWS_ACCESS_KEY_ID',)),
    Entry('s3-write', 'S3WriterTool', 'Write to S3',
          'Upload a file to an Amazon S3 bucket.',
          'cloud', risk=RISK_WRITE, env_any=('AWS_ACCESS_KEY_ID',)),
    Entry('bedrock-kb', 'BedrockKBRetrieverTool', 'Search a Bedrock knowledge base',
          'Retrieve from an AWS Bedrock knowledge base.',
          'cloud', env_any=('AWS_ACCESS_KEY_ID',)),

    # ── Code & sandboxes ─────────────────────────────────────────────
    Entry('e2b-python', 'E2BPythonTool', 'Run Python (E2B sandbox)',
          'Execute Python in an isolated remote sandbox. Runs code an agent '
          'wrote — enable deliberately.',
          'code', risk=RISK_EXECUTE, env_any=('E2B_API_KEY',)),
    Entry('daytona-python', 'DaytonaPythonTool', 'Run Python (Daytona sandbox)',
          'Execute Python in a Daytona workspace.',
          'code', risk=RISK_EXECUTE, env_any=('DAYTONA_API_KEY',)),

    # ── Utilities ────────────────────────────────────────────────────
    Entry('wait', 'WaitTool', 'Wait',
          'Pause before the next step — for rate limits or letting a slow '
          'job finish.',
          'utility'),
]

BY_SLUG = {entry.slug: entry for entry in CATALOGUE}


def describe(entry, enabled=False):
    """One catalogue card's worth of data, ready for a template."""
    state, detail = status(entry)
    hint = STATUS_HINTS.get(state, '')
    return {
        'slug': entry.slug,
        'label': entry.label,
        'blurb': entry.blurb,
        'category': entry.category,
        'category_label': CATEGORY_LABELS.get(entry.category, entry.category),
        'icon': CATEGORY_ICONS.get(entry.category, 'wrench'),
        'risk': entry.risk,
        'status': state,
        'status_label': STATUS_LABELS.get(state, state),
        'status_hint': hint.format(detail=detail) if hint else '',
        'usable': state == READY,
        'enabled': enabled,
    }


def listing(enabled_slugs=(), query='', category=''):
    """The whole catalogue, filtered — what the Tools page renders."""
    needle = (query or '').strip().lower()
    rows = []
    for entry in CATALOGUE:
        if category and entry.category != category:
            continue
        if needle and needle not in f'{entry.label} {entry.blurb} {entry.slug}'.lower():
            continue
        rows.append(describe(entry, enabled=entry.slug in set(enabled_slugs)))
    return rows


def category_counts(enabled_slugs=()):
    """Sidebar counts, so a category with nothing in it still reads honestly."""
    counts = {key: 0 for key, _, _ in CATEGORIES}
    for entry in CATALOGUE:
        counts[entry.category] = counts.get(entry.category, 0) + 1
    return [
        {'key': key, 'label': label, 'icon': icon, 'count': counts.get(key, 0)}
        for key, label, icon in CATEGORIES
    ]
