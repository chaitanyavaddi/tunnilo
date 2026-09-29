from django.core.exceptions import PermissionDenied

from core.mixins import OrgMemberRequiredMixin, org_scoped_permission_mixin
from teams.models import Team
from teams.service import TeamService

TeamPermissionRequiredMixin = org_scoped_permission_mixin(
    Team, lookup_kwarg='team_slug', attr_name='team',
)


class CurrentTeamPermissionRequiredMixin(OrgMemberRequiredMixin):
    """Team-scoped gate when the team is the sidebar pick, not a URL slug.

    Same contract as TeamPermissionRequiredMixin: set `permission_required`,
    read `self.team`. Used by pages under the current team (/integrations/,
    /tasks/, …) rather than /teams/<slug>/.
    """
    permission_required = None

    def dispatch(self, request, *args, **kwargs):
        # OrgMemberRequiredMixin redirects anonymous / non-members. After that
        # gate, resolve the current team and enforce the named perm — same
        # story as the slug mixin, different lookup.
        if not request.user.is_authenticated or not getattr(request, 'org', None):
            return super().dispatch(request, *args, **kwargs)

        from orgs.models import OrgMember
        if not OrgMember.objects.filter(user=request.user, org=request.org).exists():
            return super().dispatch(request, *args, **kwargs)

        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise PermissionDenied('Join a team before opening this page.')
        if self.permission_required and not request.user.has_perm(
                self.permission_required, team):
            raise PermissionDenied(
                f'Missing permission: {self.permission_required}')
        self.team = team
        request.team = team
        return super().dispatch(request, *args, **kwargs)
