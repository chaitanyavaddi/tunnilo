"""The Operations half of the Library, and the agent-side link/detach/promote.

Mounted at /library/operations/ so it sits beside Knowledge in one Library,
with the same org-or-team tabs and the same kind of folders.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from agents.library import Availability, Level, LibraryOps, LibraryRefused, OpScope
from agents.mixins import AgentPermissionRequiredMixin, OperationPermissionRequiredMixin
from agents.models import LibraryOperation
from core.mixins import OrgMemberRequiredMixin
from knowledge.folders import FolderRefused, Folders
from knowledge.models import KnowledgeSource, LibraryFolder
from knowledge.service import KnowledgeService
from teams.models import Team

ORG = 'org'
FolderKind = LibraryFolder.Kind


def _team(request, value):
    if not value or value == ORG:
        return None
    team = Team.objects.filter(org=request.org, pk=value).first() if str(value).isdigit() else None
    if team is None:
        raise Http404
    return team


def _scope_from_post(request) -> OpScope:
    destination = request.POST.get('destination', '')
    if destination == ORG:
        availability = request.POST.get('availability', Availability.ALL)
        if availability not in Availability.values:
            availability = Availability.ALL
        teams = frozenset(Team.objects.filter(
            org=request.org, pk__in=[t for t in request.POST.getlist('teams') if t.isdigit()]
        ).values_list('pk', flat=True))
        if availability == Availability.SELECTED and not teams:
            raise LibraryRefused('Pick at least one team, or make it available to all teams.')
        return OpScope(Level.ORG, None, availability, teams)
    team = _team(request, destination)
    if team is None:
        raise LibraryRefused('Choose a library.')
    return OpScope(Level.TEAM, team.pk)


def _require_add(request, scope: OpScope):
    team = Team.objects.filter(pk=scope.team_id).first() if scope.team_id else None
    if not LibraryOps.can_add(request.user, request.org, team):
        raise PermissionDenied


def _destinations(user, org):
    options = []
    if LibraryOps.can_add(user, org, None):
        options.append({'value': ORG, 'label': 'Org library'})
    for team in KnowledgeService.teams_for(user, org):
        if LibraryOps.can_add(user, org, team):
            options.append({'value': str(team.pk), 'label': f'{team.name} library'})
    return options


def _belongs(op, folder) -> bool:
    if folder.org_id != op.org_id or folder.kind != FolderKind.OPERATION:
        return False
    return folder.team_id is None if op.level == Level.ORG else folder.team_id == op.team_id


class LibraryOperationListView(OrgMemberRequiredMixin, View):

    def get(self, request):
        org, user = request.org, request.user
        teams = list(KnowledgeService.teams_for(user, org))
        tabs = [{'value': ORG, 'label': 'Org library'}] + [
            {'value': str(t.pk), 'label': t.name} for t in teams]
        active = request.GET.get('library') or ORG
        team = next((t for t in teams if str(t.pk) == active), None)
        if team is None:
            active = ORG

        visible = LibraryOps.visible_to(user, org).prefetch_related('teams', 'linked__agent')
        if team is None:
            own = [op for op in visible if op.level == Level.ORG]
            shared = []
        else:
            available = list(visible.filter(level=Level.TEAM, team=team)) + [
                op for op in visible.filter(level=Level.ORG) if OpScope.of(op).covers_team(team.pk)]
            own = [op for op in available if op.level == Level.TEAM]
            shared = [op for op in available if op.level == Level.ORG]
        folders = list(Folders.of(org, team, FolderKind.OPERATION))
        folder_ids = {f.pk for f in folders}
        return render(request, 'pages/library/operations.html', {
            'tabs': tabs, 'active': active, 'team': team,
            'groups': [{'folder': f, 'ops': [op for op in own if op.folder_id == f.pk]} for f in folders],
            'unfiled': [op for op in own if op.folder_id not in folder_ids],
            'shared': shared,
            'count': len(own) + len(shared),
            'destinations': _destinations(user, org),
            'can_shelve': Folders.can_manage(user, org, team),
        })


class LibraryOperationCreateView(OrgMemberRequiredMixin, View):

    def post(self, request):
        try:
            scope = _scope_from_post(request)
            _require_add(request, scope)
            op = LibraryOps.create(request.user, request.org, scope, name=request.POST.get('name', ''))
        except LibraryRefused as refused:
            messages.error(request, str(refused))
            return redirect('library_ops:list')
        return redirect('library_ops:edit', public_id=op.public_id)


class _LibraryOpView(OrgMemberRequiredMixin, View):
    manage = True

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.op = get_object_or_404(LibraryOperation, org=request.org, public_id=kwargs['public_id'])
            if not LibraryOps.visible_to(request.user, request.org).filter(pk=self.op.pk).exists():
                raise Http404
            self.can_manage = LibraryOps.can_manage(request.user, self.op)
            if self.manage and request.method == 'POST' and not self.can_manage:
                raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class LibraryOperationEditView(_LibraryOpView):

    def get(self, request, public_id):
        return self._render(request)

    def post(self, request, public_id):
        op, action = self.op, request.POST.get('action', 'details')
        try:
            if action == 'details':
                LibraryOps.save(op, name=request.POST.get('name'),
                                description=request.POST.get('description', ''),
                                markdown=request.POST.get('markdown', ''))
                messages.success(request, f'Saved. {op.linked.count()} linked agent'
                                          f'{"s" if op.linked.count() != 1 else ""} updated.')
            elif action == 'knowledge_add':
                source = get_object_or_404(KnowledgeSource, pk=request.POST.get('source') or 0, org=request.org)
                LibraryOps.set_knowledge(op, list(op.knowledge_sources.all()) + [source])
            elif action == 'knowledge_remove':
                LibraryOps.set_knowledge(op, list(op.knowledge_sources.exclude(pk=request.POST.get('source') or 0)))
            elif action == 'scope':
                scope = _scope_from_post(request)
                _require_add(request, scope)
                LibraryOps.set_scope(op, scope)
                if op.folder_id and not _belongs(op, op.folder):
                    op.folder = None
                    op.save(update_fields=['folder', 'updated_at'])
                messages.success(request, 'Access updated')
            elif action == 'delete':
                LibraryOps.delete(op)
                messages.success(request, 'Deleted')
                return redirect('library_ops:list')
        except LibraryRefused as refused:
            messages.error(request, str(refused))
            return self._render(request)
        return redirect('library_ops:edit', public_id=op.public_id)

    def _render(self, request):
        op = self.op
        audience = list(OpScope.of(op).audience(request.org))
        attached = list(op.knowledge_sources.all())
        # Only what every team in the audience can read is offered.
        candidates = None
        for team in audience:
            ids = set(KnowledgeService.team_library(team).values_list('pk', flat=True))
            candidates = ids if candidates is None else candidates & ids
        offer = (KnowledgeSource.objects.filter(pk__in=candidates or [])
                 .exclude(pk__in=[s.pk for s in attached]).order_by('name'))
        return render(request, 'pages/library/operation_edit.html', {
            'op': op, 'can_manage': self.can_manage,
            'attached': attached, 'offer': offer,
            'linked': list(op.linked.select_related('agent')),
            'destinations': _destinations(request.user, request.org),
            'destination': ORG if op.level == Level.ORG else str(op.team_id),
            'availability': op.availability,
            'all_teams': request.org.teams.order_by('name'),
            'chosen_teams': set(op.teams.values_list('pk', flat=True)),
        })


class LibraryOperationMoveView(OrgMemberRequiredMixin, View):
    """A drop: one operation into a folder of its library, or to the top."""

    def post(self, request):
        op = get_object_or_404(LibraryOperation, org=request.org, pk=request.POST.get('operation') or 0)
        if not LibraryOps.can_manage(request.user, op):
            raise PermissionDenied
        folder = None
        if request.POST.get('folder'):
            folder = get_object_or_404(LibraryFolder, org=request.org, pk=request.POST['folder'])
            if not _belongs(op, folder):
                return HttpResponse('That folder is in a different library.', status=400)
        op.folder = folder
        op.save(update_fields=['folder', 'updated_at'])
        return HttpResponse(status=204)


class LibraryFolderCreateView(OrgMemberRequiredMixin, View):
    def post(self, request):
        team = _team(request, request.POST.get('library'))
        if not Folders.can_manage(request.user, request.org, team):
            raise PermissionDenied
        try:
            Folders.create(request.user, request.org, team, request.POST.get('name', ''), FolderKind.OPERATION)
        except FolderRefused as refused:
            messages.error(request, str(refused))
        return redirect(f"{reverse('library_ops:list')}?library={team.pk if team else ORG}")


# ── From the agent's side ────────────────────────────────────────────

class AgentLinkLibraryOperationView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        op = get_object_or_404(LibraryOperation, org=request.org, public_id=request.POST.get('operation') or None)
        try:
            operation = LibraryOps.link(op, self.agent, request.user)
        except LibraryRefused as refused:
            messages.error(request, str(refused))
            return redirect('agents:detail', public_id=self.agent.public_id)
        return redirect('agents:operation', public_id=operation.public_id)


class OperationPromoteView(OperationPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        try:
            scope = _scope_from_post(request)
            _require_add(request, scope)
            op = LibraryOps.promote(self.operation, request.user, scope)
        except LibraryRefused as refused:
            messages.error(request, str(refused))
            return redirect('agents:operation', public_id=self.operation.public_id)
        messages.success(request, f'"{op.name}" is in the library. This agent follows it.')
        return redirect('agents:operation', public_id=self.operation.public_id)


class OperationDetachView(OperationPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        LibraryOps.detach(self.operation)
        messages.success(request, 'Detached. This copy is now this agent\'s own to edit.')
        return redirect('agents:operation', public_id=self.operation.public_id)
