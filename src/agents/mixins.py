from core.mixins import org_scoped_permission_mixin
from agents.models import Agent

# `folder` rides along because the workspace renders the agent's branch of
# the browser tree on the same request that loads it.
AgentPermissionRequiredMixin = org_scoped_permission_mixin(
    Agent, lookup_kwarg='agent_slug', attr_name='agent',
    queryset=Agent.objects.select_related('team', 'owner', 'folder'),
)
