from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404

from core.mixins import org_scoped_permission_mixin
from agents.models import Agent
from agents.operations import OperationService

# `folder` rides along because the workspace renders the agent's branch of
# the browser tree on the same request that loads it.
AgentPermissionRequiredMixin = org_scoped_permission_mixin(
    Agent, lookup_kwarg='public_id', filter_field='public_id', attr_name='agent',
    queryset=Agent.objects.select_related('team', 'owner', 'folder'),
)


class OperationPermissionRequiredMixin(LoginRequiredMixin):
    """Loads an operation from its opaque public_id and checks the agent
    permission against it. Editor / save / attach live on this id so a
    rename never moves the URL, and neighbours cannot be guessed."""
    login_url = '/login/'
    permission_required = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        operation = OperationService.open_by_public_id(
            request.org, kwargs.get('public_id'))
        if operation is None:
            raise Http404('No such operation')
        self.operation = operation
        self.agent = operation.agent
        request.agent = self.agent
        if self.permission_required and not request.user.has_perm(
                self.permission_required, self.agent):
            raise PermissionDenied(f'Missing permission: {self.permission_required}')
        return super().dispatch(request, *args, **kwargs)
