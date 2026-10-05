from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View

from core import r2
from core.mixins import OrgMemberRequiredMixin
from knowledge.access import ScopeBlocked
from knowledge.engine import ACCEPT, MAX_BYTES, IngestError
from knowledge.folders import FolderRefused, Folders
from knowledge.mixins import KnowledgeSourcePermissionRequiredMixin
from knowledge.models import KnowledgeSource, LibraryFolder
from knowledge.schemas import ORG, ScopeForm, permission_for
from knowledge.service import KnowledgeService
from utils.view_helper import redirect_to

TEMPLATE_LIST = 'pages/library/list.html'
TEMPLATE_EDIT = 'pages/library/edit.html'

Kind = KnowledgeSource.Kind


def _destinations(user, org):
    """Libraries this person may add to: the org's, if they are an org admin,
    then each team they are a member of."""
    options = []
    if user.has_perm('knowledge.add_to_org_library', org):
        options.append({'value': ORG, 'label': 'Org library'})
    for team in KnowledgeService.teams_for(user, org):
        if user.has_perm('knowledge.add_to_team_library', team):
            options.append({'value': str(team.pk), 'label': f'{team.name} library'})
    return options


class KnowledgeSourceListView(OrgMemberRequiredMixin, View):
    """The org library, then one tab per team library the person can open,
    filterable by kind. While anything is still being read the table polls
    itself (see list.html), so a status changes on screen without a reload."""

    def get(self, request):
        org, user = request.org, request.user
        teams = list(KnowledgeService.teams_for(user, org))
        tabs = [{'value': ORG, 'label': 'Org library'}] + [
            {'value': str(t.pk), 'label': t.name} for t in teams]

        active = request.GET.get('library') or ORG
        team = next((t for t in teams if str(t.pk) == active), None)
        if team is None:
            active = ORG
        sources = (KnowledgeService.team_library(team) if team
                   else KnowledgeService.org_library(user, org))

        kind = request.GET.get('kind', '')
        if kind in Kind.values:
            sources = sources.filter(kind=kind)
        sources = list(sources.select_related('team', 'agent', 'folder')
                       .prefetch_related('teams', 'operations'))

        # This library's own items are filed in its folders; a team tab also
        # shows the org's items shared with it, below, unfiled and unmovable.
        own_level = KnowledgeSource.Level.TEAM if team else KnowledgeSource.Level.ORG
        own = [s for s in sources if s.level == own_level]
        folders = list(Folders.of(org, team))
        folder_ids = {f.pk for f in folders}
        groups = [{'folder': f, 'sources': [s for s in own if s.folder_id == f.pk]} for f in folders]

        return render(request, TEMPLATE_LIST, {
            'tabs': tabs, 'active': active, 'team': team,
            'groups': groups,
            'unfiled': [s for s in own if s.folder_id not in folder_ids],
            'shared': [s for s in sources if s.level != own_level],
            'count': len(sources),
            'kind': kind,
            'kinds': [{'value': '', 'label': 'All'}] + [
                {'value': v, 'label': label} for v, label in Kind.choices],
            'busy': any(s.busy for s in sources),
            'can_add': bool(_destinations(user, org)),
            'can_shelve': Folders.can_manage(user, org, team),
        })


class KnowledgeSourceCreateView(OrgMemberRequiredMixin, View):
    """The old "new document" page. Adding now happens in the dialog."""

    def get(self, request):
        library = request.GET.get('library', '')
        suffix = f'&library={library}' if library else ''
        return redirect(f"{reverse('knowledge:list')}?add=file{suffix}")


class KnowledgeSourceEditView(KnowledgeSourcePermissionRequiredMixin, View):
    permission_required = 'knowledge.edit_source'

    def get(self, request, source_slug):
        return self._render(request)

    def post(self, request, source_slug):
        action = request.POST.get('action', 'details')
        if action == 'scope':
            return self._rescope(request)
        if action == 'file':
            return self._replace(request)
        if action == 'read_again':
            KnowledgeService.read_again(self.source, request.POST.get('refresh'))
            messages.success(request, 'Reading it again now.')
            return self._back(request)

        name = request.POST.get('name', '').strip()
        if not name:
            messages.error(request, 'Name is required')
            return self._render(request)
        KnowledgeService.rename(self.source, name, request.POST.get('content'))
        messages.success(request, 'Saved')
        return self._back(request)

    def _rescope(self, request):
        form = ScopeForm.from_post(request)
        scope, target = form.resolve(request.org)
        if scope is None:
            messages.error(request, form.error)
            return self._render(request, form)
        if not request.user.has_perm(permission_for(target), target):
            raise PermissionDenied
        try:
            KnowledgeService.set_scope(self.source, scope)
        except ScopeBlocked as blocked:
            messages.error(request, str(blocked))
            return self._render(request, form)
        messages.success(request, 'Access updated')
        return self._back(request)

    def _replace(self, request):
        upload = request.FILES.get('file')
        if upload is None:
            messages.error(request, 'Choose a file to upload.')
            return self._render(request)
        try:
            KnowledgeService.replace_file(self.source, upload)
        except IngestError as rejected:
            messages.error(request, str(rejected))
            return self._render(request)
        messages.success(request, 'File replaced. Reading it now.')
        return self._back(request)

    def _render(self, request, form=None):
        source = self.source
        if form is not None:
            destination, availability = form.destination, form.availability
            chosen = {int(t) for t in form.team_ids}
        else:
            destination = ORG if source.level == KnowledgeSource.Level.ORG else str(source.team_id)
            availability = source.availability
            chosen = set(source.teams.values_list('pk', flat=True))
        return render(request, TEMPLATE_EDIT, {
            'source': source,
            'used_by': [link.operation for link in
                        source.source_operations.select_related('operation__agent')],
            'destinations': _destinations(request.user, request.org),
            'destination': destination, 'availability': availability,
            'all_teams': request.org.teams.order_by('name'), 'chosen_teams': chosen,
            'accept': ACCEPT, 'max_mb': MAX_BYTES // (1024 * 1024),
            'uploads_ready': r2.configured(),
            'refresh_options': KnowledgeSource.Refresh.choices,
            'preview': (source.extracted_text or '')[:4000],
        })

    def _back(self, request):
        return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': self.source.slug}))


class KnowledgeSourceFileView(KnowledgeSourcePermissionRequiredMixin, View):
    """Downloads the original file (or, for a web source, the markdown made of
    it) through a short-lived signed link. The bucket is private; this
    permission check is the only way in."""
    permission_required = 'knowledge.view_source'

    def get(self, request, source_slug):
        key = (self.source.markdown_key if request.GET.get('as') == 'markdown'
               else self.source.storage_key or self.source.markdown_key)
        if not key or not r2.configured():
            raise Http404
        return HttpResponseRedirect(r2.presigned_url(key, seconds=300))


class KnowledgeSourceDeleteView(KnowledgeSourcePermissionRequiredMixin, View):
    permission_required = 'knowledge.delete_source'

    def post(self, request, source_slug):
        try:
            KnowledgeService.delete(self.source)
        except ScopeBlocked as blocked:
            messages.error(request, str(blocked))
            return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': source_slug}))
        messages.success(request, 'Deleted')
        return redirect_to(request, reverse('knowledge:list'))


# ── Folders ──────────────────────────────────────────────────────────

def _library_team(request, value):
    """The team a library tab names, or None for the org library."""
    if not value or value == ORG:
        return None
    team = request.org.teams.filter(pk=value).first() if str(value).isdigit() else None
    if team is None:
        raise Http404
    return team


def _back_to_library(request, team):
    """Folders serve both halves of the Library; go back to the one used."""
    page = 'library_ops:list' if request.POST.get('back') == 'operations' else 'knowledge:list'
    return redirect(f"{reverse(page)}?library={team.pk if team else ORG}")


class FolderCreateView(OrgMemberRequiredMixin, View):
    def post(self, request):
        team = _library_team(request, request.POST.get('library'))
        if not Folders.can_manage(request.user, request.org, team):
            raise PermissionDenied
        try:
            Folders.create(request.user, request.org, team, request.POST.get('name', ''))
        except FolderRefused as refused:
            messages.error(request, str(refused))
        return _back_to_library(request, team)


class _FolderView(OrgMemberRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.folder = get_object_or_404(LibraryFolder, pk=kwargs['folder_id'], org=request.org)
            if not Folders.can_manage(request.user, request.org, self.folder.team):
                raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


class FolderRenameView(_FolderView):
    def post(self, request, folder_id):
        try:
            Folders.rename(self.folder, request.POST.get('name', ''))
        except FolderRefused as refused:
            messages.error(request, str(refused))
        return _back_to_library(request, self.folder.team)


class FolderDeleteView(_FolderView):
    def post(self, request, folder_id):
        team = self.folder.team
        Folders.delete(self.folder)
        return _back_to_library(request, team)


class SourceMoveView(OrgMemberRequiredMixin, View):
    """A drop: one source into a folder, or (folder empty) to the top."""

    def post(self, request):
        source = get_object_or_404(KnowledgeSource, pk=request.POST.get('source') or 0, org=request.org)
        if not request.user.has_perm('knowledge.edit_source', source):
            raise PermissionDenied
        folder = None
        if request.POST.get('folder'):
            folder = get_object_or_404(LibraryFolder, pk=request.POST['folder'], org=request.org)
        try:
            Folders.file(source, folder)
        except FolderRefused as refused:
            return HttpResponse(str(refused), status=400)
        return HttpResponse(status=204)
