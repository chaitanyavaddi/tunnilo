from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from core import r2
from core.mixins import OrgMemberRequiredMixin
from knowledge.access import ScopeBlocked
from knowledge.engine import ACCEPT, MAX_BYTES, IngestError
from knowledge.mixins import KnowledgeSourcePermissionRequiredMixin
from knowledge.models import KnowledgeSource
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
        sources = list(sources.select_related('team', 'agent').prefetch_related('teams', 'operations'))

        return render(request, TEMPLATE_LIST, {
            'tabs': tabs, 'active': active, 'team': team, 'sources': sources,
            'kind': kind,
            'kinds': [{'value': '', 'label': 'All'}] + [
                {'value': v, 'label': label} for v, label in Kind.choices],
            'busy': any(s.busy for s in sources),
            'can_add': bool(_destinations(user, org)),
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
