"""CrewAI's unified Memory, behind the adapter boundary.

Along with crewai_adapter.py this is the only place that imports crewai.
Callers go through engine.commands and never see a Memory instance.

## Measured costs, which drive the design here

  remember()        5.3 – 7.5s   and it BLOCKS, despite the docs calling
                                 saves non-blocking. Explicit scope and
                                 categories don't help — it's the
                                 consolidation/dedup analysis, not scope
                                 inference (a raw embed of the same text is
                                 0.64s, so ~90% is CrewAI's own work).
  recall(shallow)   0.6 – 0.7s   no LLM calls.

6 seconds is not something a user waits for on top of a 3–8s reply, so writes
go to a small bounded pool and the request returns without them. Recall is
cheap enough to do inline.

## Embedder

CrewAI's own `google-generativeai` provider needs Google's *deprecated*
package of that name. This project has the modern `google-genai` SDK (via
crewai[google-genai]), so rather than install a sunset dependency we pass a
callable, which is a documented extension point. Anything else in CrewAI's
provider table still works — set AGENT_MEMORY_EMBEDDER to a config dict.

## Storage

LanceDB on local disk by default: fine for one process or several workers on
one machine, wrong for multiple containers — the files aren't shared, so each
instance would build its own memory and a redeploy would lose it. CrewAI also
ships a Qdrant backend for that case; point AGENT_MEMORY_STORAGE at a
StorageBackend instance to use it.
"""
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor

# ponytail: reads django.conf.settings directly (AGENT_MEMORY_ENABLED/
# EMBEDDER/STORAGE/LLM). The most deeply settings-coupled file in engine/ —
# thread these through as a config object passed to _get() if engine ever
# needs to run without Django configured.
from django.conf import settings

logger = logging.getLogger(__name__)

# Bounded on purpose. A write is ~6s, so an unbounded pool under load would
# be an unbounded thread count; queueing them is the correct back-pressure.
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix='agent-memory')

_memory = None
_lock = threading.Lock()


class GeminiEmbedder:
    """chromadb-style embedding callable over the modern google-genai SDK.

    Returns 3072-dimensional vectors, matching the dimension of CrewAI's
    default (OpenAI text-embedding-3-large) — so an existing store built on
    the default won't hit a dimension mismatch if it switches to this.
    """
    MODEL = 'gemini-embedding-001'

    def __init__(self, api_key=None, model=None):
        from google import genai

        self.MODEL = model or self.MODEL
        self._client = genai.Client(
            api_key=api_key or os.environ.get('GOOGLE_API_KEY')
            or os.environ.get('GEMINI_API_KEY')
        )

    def name(self):
        return self.MODEL

    def __call__(self, input):
        docs = [input] if isinstance(input, str) else list(input)
        result = self._client.models.embed_content(model=self.MODEL, contents=docs)
        return [list(e.values) for e in result.embeddings]


def _build_embedder():
    """Whatever AGENT_MEMORY_EMBEDDER says, else Gemini, else CrewAI's default.

    A config dict goes through CrewAI's own provider factory, so every
    provider in its table stays available.
    """
    configured = getattr(settings, 'AGENT_MEMORY_EMBEDDER', None)
    if configured:
        if callable(configured):
            return configured
        from crewai.rag.embeddings.factory import build_embedder
        return build_embedder(configured)

    if os.environ.get('GOOGLE_API_KEY') or os.environ.get('GEMINI_API_KEY'):
        return GeminiEmbedder()

    # No Google key: fall through to CrewAI's default, which needs
    # OPENAI_API_KEY. If that's absent too, memory is simply unavailable —
    # available() below is what stops us getting here.
    return None


def available():
    """Whether memory can run at all. Checked before every operation so a
    deployment with no embedder credential degrades to no memory rather than
    raising into a user's chat turn."""
    if not getattr(settings, 'AGENT_MEMORY_ENABLED', False):
        return False
    if getattr(settings, 'AGENT_MEMORY_EMBEDDER', None):
        return True
    return bool(os.environ.get('GOOGLE_API_KEY')
                or os.environ.get('GEMINI_API_KEY')
                or os.environ.get('OPENAI_API_KEY'))


def _get():
    """The process-wide Memory instance.

    One instance, not one per request: it owns a LanceDB handle and a
    background pool, and building it per turn would thrash both. Scoping is
    per-call rather than per-instance — see engine.memory for why every call
    passes an explicit scope.
    """
    global _memory
    if _memory is not None:
        return _memory
    with _lock:
        if _memory is not None:
            return _memory
        from crewai import Memory

        kwargs = {}
        storage = getattr(settings, 'AGENT_MEMORY_STORAGE', None)
        if storage:
            kwargs['storage'] = storage

        embedder = _build_embedder()
        if embedder is not None:
            kwargs['embedder'] = embedder

        # Memory uses an LLM for consolidation decisions and deep-recall
        # analysis, defaulting to gpt-4o-mini. Point it at whatever this
        # deployment actually holds a key for.
        llm = getattr(settings, 'AGENT_MEMORY_LLM', None)
        if llm:
            kwargs['llm'] = llm

        _memory = Memory(**kwargs)
        logger.info('Agent memory initialised (storage=%s)', storage or 'default')
        return _memory


# ── Operations ───────────────────────────────────────────────────────
# Each takes an explicit scope. There is no unscoped variant on purpose:
# recall with scope=None returns records from every scope in the store, which
# in this application means every org's. Verified, not assumed.

def recall(scope, query, limit=5):
    """Relevant memories for `scope`, as plain strings. Never raises."""
    if not available() or not scope or not query:
        return []
    try:
        matches = _get().recall(
            query, scope=scope, limit=limit,
            # shallow = pure vector search, no LLM call. Predictable latency
            # matters more here than the marginal quality of deep recall.
            depth='shallow',
        )
    except Exception:
        logger.exception('Memory recall failed for scope %s', scope)
        return []

    out = []
    for match in matches or []:
        record = getattr(match, 'record', None) or match
        content = getattr(record, 'content', None)
        if content is None and isinstance(record, dict):
            content = record.get('content')
        if content:
            out.append(str(content))
    return out


def remember_async(scope, content, categories=None, metadata=None):
    """Queue a write. Returns immediately.

    Deliberately fire-and-forget: a failed or lost memory write must never
    affect the turn that produced it. Worst case on a worker restart is one
    lost memory, which is a fair trade for not making the user wait ~6s.
    """
    if not available() or not scope or not content:
        return
    _POOL.submit(_remember, scope, content, categories, metadata)


def _remember(scope, content, categories, metadata):
    try:
        _get().remember(content, scope=scope,
                        categories=categories or None,
                        metadata=metadata or None)
    except Exception:
        logger.exception('Memory write failed for scope %s', scope)


def forget(scope, metadata_filter=None):
    """Delete memories under `scope`, optionally only those matching
    `metadata_filter` (e.g. one chat's contributions)."""
    if not available() or not scope:
        return
    try:
        _get().forget(scope=scope, metadata_filter=metadata_filter or None)
    except Exception:
        logger.exception('Memory forget failed for scope %s', scope)


def reset(scope):
    """Drop everything under `scope`."""
    if not available() or not scope:
        return
    try:
        _get().reset(scope=scope)
    except Exception:
        logger.exception('Memory reset failed for scope %s', scope)


def drain():
    """Block until queued writes finish. For tests and shutdown, not requests."""
    if _memory is None:
        return
    try:
        if hasattr(_memory, 'drain_writes'):
            _memory.drain_writes()
    except Exception:
        logger.exception('Draining memory writes failed')
