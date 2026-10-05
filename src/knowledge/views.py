from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from core import r2
from core.mixins import OrgMemberRequiredMixin
from knowledge import files, web
from knowledge.access import ScopeBlocked
from knowledge.mixins import KnowledgeSourcePermissionRequiredMixin
from knowledge.models import KnowledgeSource
from knowledge.schemas import ORG, ScopeForm, permission_for
from knowledge.service import KnowledgeService
from orgs.rules import is_org_admin
from utils.view_helper import redirect_to

TEMPLATE_LIST = 'pages/library/list.html'
TEMPLATE_NEW  = 'pages/library/new.html'
TEMPLATE_EDIT = 'pages/library/edit.html'


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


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


def _scope_context(request, source=None, form=None):
    org = request.org
    if form is not None:
        destination, availability = form.destination, form.availability
        chosen = {int(t) for t in form.team_ids}
    elif source is not None:
        destination = ORG if source.level == KnowledgeSource.Level.ORG else str(source.team_id)
        availability = source.availability
        chosen = set(source.teams.values_list('pk', flat=True))
    else:
        destination, availability, chosen = request.GET.get('library', ''), 'all', set()
    return {
        'destinations': _destinations(request.user, org),
        'destination': destination,
        'availability': availability,
        'all_teams': org.teams.order_by('name'),
        'chosen_teams': chosen,
        'accept': files.ACCEPT,
        'max_mb': files.MAX_BYTES // (1024 * 1024),
        'uploads_ready': r2.configured(),
        'refresh_options': KnowledgeSource.Refresh.choices,
    }


class KnowledgeSourceListView(OrgMemberRequiredMixin, View):
    """The org library, then one tab per team library the person can open."""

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

        return render(request, TEMPLATE_LIST, {
            'tabs': tabs, 'active': active, 'team': team, 'sources': sources,
            'can_add': bool(_destinations(user, org)),
            'is_org_admin': is_org_admin(user, org),
        })


class KnowledgeSourceCreateView(OrgMemberRequiredMixin, View):

    def get(self, request):
        return render(request, TEMPLATE_NEW, _scope_context(request))

    def post(self, request):
        form = ScopeForm.from_post(request)
        name = request.POST.get('name', '').strip()
        content = request.POST.get('content', '').strip()
        upload = request.FILES.get('file')
        url = request.POST.get('url', '').strip()

        def again(error):
            messages.error(request, error)
            return render(request, TEMPLATE_NEW, {
                **_scope_context(request, form=form), 'name': name, 'content': content,
                'url': url})

        scope, target = form.resolve(request.org)
        if scope is None:
            return again(form.error)
        if not request.user.has_perm(permission_for(target), target):
            raise PermissionDenied
        if url:
            try:
                source = KnowledgeService.create_link(
                    request.org, request.user, url=url, scope=scope, name=name,
                    whole_site=request.POST.get('whole_site') == 'on',
                    max_pages=_int(request.POST.get('max_pages'), 25),
                    refresh=request.POST.get('refresh', ''))
            except web.LinkRejected as rejected:
                return again(str(rejected))
            messages.success(request, f'"{source.name}" added. Reading it now — this can take a minute.')
            return redirect_to(request, f"{reverse('knowledge:list')}?library={form.destination}")

        if upload is None and not content:
            return again('Upload a file, paste the text, or add a link.')
        if upload is None and not name:
            return again('Give the document a name.')

        try:
            source = KnowledgeService.create(
                request.org, request.user, name=name, scope=scope,
                content=content, upload=upload)
        except files.FileRejected as rejected:
            return again(str(rejected))

        if upload is not None and not source.extracted_text:
            messages.warning(request, f'"{source.name}" is saved, but no text could be read '
                                      'from it — a scanned PDF, perhaps. Agents will not be '
                                      'able to read it.')
        else:
            messages.success(request, f'"{source.name}" added')
        return redirect_to(request, f"{reverse('knowledge:list')}?library={form.destination}")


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
        if action == 'fetch':
            return self._fetch(request)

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

    def _fetch(self, request):
        """Change how often a web source refreshes and, either way, read it again now."""
        refresh = request.POST.get('refresh', self.source.refresh)
        if refresh in KnowledgeSource.Refresh.values:
            self.source.refresh = refresh
        self.source.fetch_status = KnowledgeSource.Fetch.PENDING
        self.source.save(update_fields=['refresh', 'fetch_status', 'updated_at'])
        KnowledgeService.queue_fetch(self.source)
        messages.success(request, 'Reading it again now.')
        return self._back(request)

    def _replace(self, request):
        upload = request.FILES.get('file')
        if upload is None:
            messages.error(request, 'Choose a file to upload.')
            return self._render(request)
        try:
            KnowledgeService.replace_file(self.source, upload)
        except files.FileRejected as rejected:
            messages.error(request, str(rejected))
            return self._render(request)
        messages.success(request, 'File replaced')
        return self._back(request)

    def _render(self, request, form=None):
        return render(request, TEMPLATE_EDIT, {
            'source': self.source,
            'used_by': [link.operation for link in
                        self.source.source_operations.select_related('operation__agent')],
            **_scope_context(request, source=self.source, form=form),
        })

    def _back(self, request):
        return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': self.source.slug}))


class KnowledgeSourceFileView(KnowledgeSourcePermissionRequiredMixin, View):
    """Downloads the original file through a short-lived signed link. The
    bucket is private; this permission check is the only way in."""
    permission_required = 'knowledge.view_source'

    def get(self, request, source_slug):
        if not self.source.storage_key or not r2.configured():
            raise Http404
        return HttpResponseRedirect(r2.presigned_url(self.source.storage_key, seconds=300))


class KnowledgeSourceDeleteView(KnowledgeSourcePermissionRequiredMixin, View):
    permission_required = 'knowledge.delete_source'

    def post(self, request, source_slug):
        try:
            KnowledgeService.delete(self.source)
        except ScopeBlocked as blocked:
            messages.error(request, str(blocked))
            return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': source_slug}))
        messages.success(request, 'Document deleted')
        return redirect_to(request, reverse('knowledge:list'))
