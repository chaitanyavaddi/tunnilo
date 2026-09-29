from django.shortcuts import render
from django.urls import reverse
from django.views import View
from django.contrib import messages
from django.contrib.auth import get_user_model
from rules.contrib.views import PermissionRequiredMixin

from core.mixins import OrgMemberRequiredMixin
from teams.mixins import TeamPermissionRequiredMixin
from teams.schemas import TeamCreateSchema, TeamMemberAddSchema, TeamMemberRoleSchema
from teams.service import TeamService
from utils.view_helper import htmx, redirect_to, safe_path

TEMPLATE_CREATE = 'pages/teams/form.html'
TEMPLATE_DETAIL = 'pages/teams/detail.html'
TEMPLATE_EDIT   = 'pages/teams/form.html'

User = get_user_model()


def _team_url(team):
    return reverse('teams:detail', kwargs={'team_slug': team.slug})


def _settings_pane_response(request, section: str):
    """When Settings posts here via HTMX, re-render the pane instead of leaving."""
    hx = htmx(request)
    if hx and hx.target == 'settings-pane':
        from settings_ui.panes import render_pane
        return render_pane(request, section)
    return None


class TeamListView(OrgMemberRequiredMixin, View):
    """Legacy /teams/ URL — send people to the org console list instead.

    The teams list used to render inside the team app shell, which made the
    rail light a team. The real page lives at /org/teams/.
    """
    def get(self, request):
        return redirect_to(request, reverse('org_teams'))


def _form_ctx(team=None, data=None):
    """The team form, filled from whichever source has it.

    Resolved here rather than with a chain of `|default:` in the template: a
    filter ARGUMENT that does not resolve raises, unlike a missing variable in
    `{{ }}` (renders empty) or `{% if %}` (falsy). That asymmetry 500'd the
    create page while the edit page rendered fine.
    """
    return {
        'team': team,
        'heading': f'Edit {team.name}' if team else 'New team',
        'submit_label': 'Save' if team else 'Create team',
        'name': getattr(data, 'name', '') or (team.name if team else ''),
        'bio': getattr(data, 'bio', '') or (team.bio if team else ''),
    }


class TeamCreateView(PermissionRequiredMixin, View):
    permission_required = 'teams.create_team'

    def get_permission_object(self):
        return self.request.org

    def get(self, request):
        return render(request, TEMPLATE_CREATE, _form_ctx())

    def post(self, request):
        hx       = htmx(request)
        data     = TeamCreateSchema.from_post(request)
        template = TEMPLATE_CREATE

        if not data.is_valid():
            return render(request, template, _form_ctx(data=data))

        if TeamService.name_taken(request.org, data.name):
            messages.error(request, f'"{data.name}" already exists')
            return render(request, template, _form_ctx(data=data))

        team, skipped = TeamService.create_team(request.org, request.user, data)
        messages.success(request, f'"{team.name}" created')
        for email in skipped:
            messages.error(request, f'"{email}" must already be an org member to be added — skipped')
        return redirect_to(request, _team_url(team))


class TeamDetailView(TeamPermissionRequiredMixin, View):
    permission_required = 'teams.view_team'

    def get(self, request, team_slug):
        return render(request, TEMPLATE_DETAIL, {
            'team': self.team,
            'teams': TeamService.get_teams(request.org),
            'members': TeamService.get_team_members(self.team),
            'available_members': TeamService.available_org_members(self.team),
            'can_manage': request.user.has_perm('teams.manage_members', self.team),
        })


class TeamEditView(TeamPermissionRequiredMixin, View):
    permission_required = 'teams.edit_team'

    def get(self, request, team_slug):
        return render(request, TEMPLATE_EDIT, _form_ctx(self.team))

    def post(self, request, team_slug):
        data = TeamCreateSchema.from_post(request)
        if not data.is_valid():
            pane = _settings_pane_response(request, 'general')
            if pane is not None:
                return pane
            return render(request, TEMPLATE_EDIT, _form_ctx(self.team, data))
        TeamService.update_team(self.team, data)
        messages.success(request, 'Team updated')
        pane = _settings_pane_response(request, 'general')
        if pane is not None:
            return pane
        return redirect_to(request, _team_url(self.team))


class TeamMemberAddView(TeamPermissionRequiredMixin, View):
    permission_required = 'teams.manage_members'

    def post(self, request, team_slug):
        data = TeamMemberAddSchema.from_post(request)
        if not data.is_valid():
            pane = _settings_pane_response(request, 'members')
            if pane is not None:
                return pane
            return redirect_to(request, _team_url(self.team))

        user = User.objects.filter(pk=data.user_id).first()
        candidate_ids = set(TeamService.available_org_members(self.team).values_list('user_id', flat=True))
        if user and not TeamService.already_member(self.team, user) and user.pk in candidate_ids:
            TeamService.add_member(self.team, user, data.role)
            messages.success(request, f'{user} added to {self.team.name}')
        else:
            messages.error(request, 'That person must already be an org member, and not already on this team')
        pane = _settings_pane_response(request, 'members')
        if pane is not None:
            return pane
        return redirect_to(request, _team_url(self.team))


class TeamMemberRemoveView(TeamPermissionRequiredMixin, View):
    permission_required = 'teams.manage_members'

    def post(self, request, team_slug, user_id):
        user = User.objects.filter(pk=user_id).first()
        if not user:
            messages.error(request, 'User not found')
        elif TeamService.is_last_admin(self.team, user):
            messages.error(request, 'Cannot remove the last admin — promote someone else first')
        else:
            TeamService.remove_member(self.team, user)
            messages.success(request, f'{user} removed from {self.team.name}')
        pane = _settings_pane_response(request, 'members')
        if pane is not None:
            return pane
        return redirect_to(request, _team_url(self.team))


class TeamMemberRoleView(TeamPermissionRequiredMixin, View):
    permission_required = 'teams.manage_members'

    def post(self, request, team_slug, user_id):
        data = TeamMemberRoleSchema.from_post(request)
        user = User.objects.filter(pk=user_id).first()
        if not data.is_valid() or not user:
            pane = _settings_pane_response(request, 'members')
            if pane is not None:
                return pane
            return redirect_to(request, _team_url(self.team))

        if (
            data.role != 'admin'
            and TeamService.is_last_admin(self.team, user)
        ):
            messages.error(request, 'Cannot demote the last admin — promote someone else first')
        elif not TeamService.already_member(self.team, user):
            messages.error(request, 'User is not on this team')
        else:
            TeamService.update_member_role(self.team, user, data.role)
            messages.success(request, f'{user.display_name} is now {data.role}')
        pane = _settings_pane_response(request, 'members')
        if pane is not None:
            return pane
        return redirect_to(request, _team_url(self.team))


class TeamDeleteView(TeamPermissionRequiredMixin, View):
    permission_required = 'teams.delete_team'

    def post(self, request, team_slug):
        self.team.delete()
        messages.success(request, 'Team deleted')
        return redirect_to(request, reverse('teams:list'))


class SetCurrentTeamView(TeamPermissionRequiredMixin, View):
    """Persists the team switcher's pick on OrgMember (DB, not session).

    GET for the rail's team tiles (`<a href>`), POST for the sidebar/
    menus that submit a form. Same effect either way — teams.view_team
    already means "is a member of this team", which is the gate.
    """
    permission_required = 'teams.view_team'

    def get(self, request, team_slug):
        return self._switch(request, request.GET.get('next', ''))

    def post(self, request, team_slug):
        return self._switch(request, request.POST.get('next', ''))

    def _switch(self, request, next_raw):
        TeamService.set_current_team(request.org, request.user, self.team)
        next_url = safe_path(next_raw) or reverse('dashboard_overview')
        return redirect_to(request, next_url)
