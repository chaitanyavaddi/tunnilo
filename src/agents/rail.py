"""What the sidebar needs to know that only an agent page can tell it.

Almost nothing, now. Which shelves are open, which one is being renamed and
what the tree contains are read for every page by core.context_processors —
the sidebar is on all of them. What is left here is the one fact only this
view has: which agent is selected, and therefore which shelf has to be open
for it to be visible at all.
"""
from agents.service import AgentService


def rail_ctx(request, team, agent=None):
    open_keys = {v for v in request.GET.get('open', '').split(',') if v}
    if agent is not None:
        # A bare /agents/<slug>/ must land with the branch already expanded.
        open_keys |= set(AgentService.ancestor_keys(request.org, agent.slug))

    return {
        'open_keys': open_keys,
        'active_agent_slug': agent.slug if agent else '',
    }
