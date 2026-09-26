"""The roster registry's screens.

Three things a group has — a name, a goal, and who is on it — so three things
these views do. There is no channel to open, no process to pick and no manager
to name: all of that belonged to the agents or to the task, and a group that
carried copies of it was a second place to change one fact.
"""
from django.contrib import messages
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from agents.groups import AgentGroupService
from agents.models import Agent
from chats.events import GroupEvents
from core.mixins import OrgMemberRequiredMixin
from teams.service import TeamService
from utils.view_helper import htmx, redirect_to

TEMPLATE_LIST   = 'pages/groups/group_list.html'
TEMPLATE_DETAIL = 'pages/groups/group_detail.html'
PARTIAL_ROSTER  = 'partials/groups/roster.html'


def _list_ctx(request, group=None):
    team = TeamService.get_current_team(request.org, request.user)
    return {
        'team': team,
        'groups': AgentGroupService.visible_to(request.user, request.org, team),
        'group': group,
        'active_slug': group.slug if group else '',
    }


def _detail_ctx(request, group):
    """The roster, and everyone who could join it. One list with an `on` flag
    rather than two, because the table is where joining happens — a list of
    who is already on it cannot be where you add more."""
    on = set(group.agents.values_list('pk', flat=True))
    candidates = (Agent.objects.visible_to(request.user)
                  .filter(org=request.org).select_related('team').order_by('name'))
    return {
        'group': group,
        'roster': [(agent, agent.pk in on) for agent in candidates],
        'member_count': len(on),
    }


class AgentGroupListView(OrgMemberRequiredMixin, View):
    def get(self, request):
        return render(request, TEMPLATE_LIST, _list_ctx(request))


class AgentGroupCreateView(OrgMemberRequiredMixin, View):
    """Made in one click and opened where it will be named — same shape as a
    draft agent, for the same reason: naming a thing before it holds anything
    is a decision nobody wants to make."""

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            messages.error(request, 'You need to be on a team before creating a group')
            return redirect_to(request, reverse('agents:group_list'))

        group = AgentGroupService.create(
            request.org, team, request.user,
            name=request.POST.get('name', ''), goal=request.POST.get('goal', ''))
        GroupEvents.created(group, actor=request.user)
        return redirect_to(request, reverse('agents:group_detail',
                                            kwargs={'group_slug': group.slug}))


class GroupMixin(OrgMemberRequiredMixin):
    """Loads the group named in the URL, org-scoped."""

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        return response

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.group_slug = kwargs.get('group_slug', '')

    @property
    def group(self):
        group = AgentGroupService.get(self.request.org, self.group_slug)
        if group is None:
            raise Http404('No such group')
        return group


class AgentGroupDetailView(GroupMixin, View):
    def get(self, request, group_slug):
        group = self.group
        ctx = _list_ctx(request, group)
        ctx.update(_detail_ctx(request, group))
        return render(request, TEMPLATE_DETAIL, ctx)


class AgentGroupSaveView(GroupMixin, View):
    """Name and goal, autosaved. Answers JSON rather than markup: the editor
    already shows what it wrote, and swapping the field out from under a
    cursor is the one thing an autosave must never do."""

    def post(self, request, group_slug):
        group = self.group
        AgentGroupService.update(group, name=request.POST.get('name'),
                                 goal=request.POST.get('goal'))
        GroupEvents.updated(group, actor=request.user)
        from django.http import JsonResponse
        return JsonResponse({'name': group.name, 'saved_at': group.updated_at.isoformat()})


class AgentGroupMemberToggleView(GroupMixin, View):
    """One agent on the roster or off it. Answers with the roster rather than
    a redirect: adding five agents should not be five page loads."""

    def post(self, request, group_slug):
        group = self.group
        added = AgentGroupService.toggle_agent(group, request.POST.get('pk', ''))
        if added is not None:
            agent = Agent.objects.filter(pk=request.POST.get('pk')).first()
            if agent is not None:
                (GroupEvents.member_added if added else GroupEvents.member_removed)(
                    group, agent, actor=request.user)
        return render(request, PARTIAL_ROSTER, _detail_ctx(request, group))


class AgentGroupDeleteView(GroupMixin, View):
    def post(self, request, group_slug):
        group = self.group
        GroupEvents.deleted(group, actor=request.user)
        AgentGroupService.delete(group)
        messages.success(request, 'Group deleted')
        return redirect_to(request, reverse('agents:group_list'))
