"""What an agent remembers about one person, in our vocabulary.

## The scope, and why it looks like this

    /org/{org_id}/agent/{agent_id}/user/{user_id}

Four things about that path are load-bearing:

**Org is outermost.** A recall can only ever see its own subtree, so no query
can cross a tenant boundary by construction rather than by care.

**Primary keys, not slugs.** `Organization.subdomain` and `Agent.slug` are
user-editable. A rename would either orphan a tenant's memories or — worse —
point them at a scope another tenant could later occupy.

**Per user, not per agent.** Everyone on an agent's team can already read
every chat with that agent (chats.rules: view_chat is owner OR team member),
so agent-level memory would leak nothing new. Pollution is the reason: two
people stating contradicting facts leaves recall to pick by embedding
distance rather than by truth or recency; "I prefer bullets" recalled into
someone else's conversation confuses who the agent is talking to; and a
single hostile paste would otherwise resurface in other people's chats
indefinitely. Per-user also survives the coming Slack path unchanged, since a
Slack message resolves to an email and then to this same user id.

**Three levels, not four.** CrewAI's guidance is to keep scope trees 2–3
levels deep — deeper trees get too sparse to retrieve well. Deleting a single
chat's memories is handled with `metadata_filter` on the chat id instead of a
fourth level, which keeps recall spanning a user's whole relationship with
the agent while still allowing granular deletion.

## Verified behaviour

Isolation was tested, not assumed: a recall scoped to one user returns
nothing written by another user of the same agent, and nothing from another
org. Recall at a *parent* scope does return children — which is exactly why
recall must be scoped at the user level and why no operation here accepts a
missing scope. An unscoped recall returns every record in the store.
"""
import logging
import re

# ponytail: reads django.conf.settings directly, so this module isn't
# importable without Django configured. Thread AGENT_MEMORY_RECALL_LIMIT
# through as a build_context() kwarg instead if engine ever needs to run
# standalone.
from django.conf import settings

logger = logging.getLogger(__name__)

# Scope segments are built from integer primary keys, so this is belt and
# braces — but a scope is a security boundary, and a path separator smuggled
# into a segment would break out of a subtree.
_SEGMENT = re.compile(r'^[A-Za-z0-9_-]+$')

CATEGORY_CONVERSATION = 'conversation'


# ── Scope construction — the only place a scope is built ─────────

def scope_for(org_id, agent_id, user_id):
    """The memory scope for one (org, agent, user). Returns None if any
    part is missing, and every operation treats None as "no memory" — so
    a caller that forgets to pass a user gets no memory rather than
    somebody else's."""
    if not (org_id and agent_id and user_id):
        return None
    parts = [str(org_id), str(agent_id), str(user_id)]
    for part in parts:
        if not _SEGMENT.match(part):
            logger.error('Refusing to build a memory scope from %r', part)
            return None
    return f'/org/{parts[0]}/agent/{parts[1]}/user/{parts[2]}'


def scope_for_chat(chat, user=None):
    """Convenience for the chats app: scope from a Chat row."""
    return scope_for(chat.org_id, chat.agent_id, (user.pk if user else chat.created_by_id))


# ── Availability ─────────────────────────────────────────────────

def enabled(agent):
    """Memory runs for this agent only if the deployment can do it at all
    AND the agent's own `memory_enabled` is set — which is what finally
    makes that checkbox in the inspector mean something."""
    if not getattr(agent, 'memory_enabled', False):
        return False
    from engine.adapters import crewai_memory
    return crewai_memory.available()


def configured():
    """Whether the deployment has what memory needs, regardless of agent."""
    from engine.adapters import crewai_memory
    return crewai_memory.available()


# ── Operations ───────────────────────────────────────────────────

def recall(agent, scope, query, limit=None):
    """Things worth telling the agent about this person, given `query`.
    Returns [] when memory is off, unavailable, or fails."""
    if not scope or not enabled(agent):
        return []
    from engine.adapters import crewai_memory
    return crewai_memory.recall(
        scope, query,
        limit=limit or getattr(settings, 'AGENT_MEMORY_RECALL_LIMIT', 5),
    )


def remember(agent, scope, content, chat_id=None, categories=None):
    """Queue something worth keeping. Returns immediately — the write
    costs ~6s and must not sit in a request."""
    if not scope or not content or not enabled(agent):
        return
    from engine.adapters import crewai_memory
    crewai_memory.remember_async(
        scope, content,
        categories=categories or [CATEGORY_CONVERSATION],
        # Tagged with the chat so deleting that chat can delete what it
        # contributed, without a fourth scope level.
        metadata={'chat_id': chat_id} if chat_id else None,
    )


def forget_chat(scope, chat_id):
    """Drop what one conversation contributed.

    Without this, deleting a chat would leave its content alive and
    recallable — the delete button would be lying, which for a
    medical-domain deployment is a data-retention problem and not just a
    bug.
    """
    if not scope or not chat_id:
        return
    from engine.adapters import crewai_memory
    crewai_memory.forget(scope, metadata_filter={'chat_id': chat_id})


def forget_user(scope):
    """Drop everything an agent remembers about one person."""
    if not scope:
        return
    from engine.adapters import crewai_memory
    crewai_memory.reset(scope)


def drain():
    """Block until queued writes land. Tests and shutdown only."""
    from engine.adapters import crewai_memory
    crewai_memory.drain()
