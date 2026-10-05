"""The Add knowledge dialog.

One dialog for every kind of source: tabs down the left (File, Web page,
Website, YouTube, Text) each counting what is queued in it, the queue itself,
and one "who can use it" choice that applies to the whole batch.

Everything queued is a draft row on the server, so closing the tab, reloading
or coming back tomorrow finds the dialog as it was left. The page remembers
the dialog was open with `?add=<tab>` in its URL; the drafts remember the rest.

The same dialog opens from the Library (`library`) and from an operation's
Knowledge tab (`op:<uuid>`). Only two things differ: which scopes are offered,
and that an operation's batch is attached to it when added.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from knowledge import engine
from knowledge.access import Scope
from knowledge.engine import IngestError
from knowledge.models import KnowledgeSource
from knowledge.schemas import ORG, ScopeForm, permission_for
from knowledge.service import KnowledgeService

TEMPLATE = 'partials/library/_add_dialog_body.html'

Kind = KnowledgeSource.Kind
Level = KnowledgeSource.Level

TABS = [
    {'value': 'file', 'label': 'Files', 'icon': 'paperclip', 'kinds': [Kind.FILE]},
    {'value': 'page', 'label': 'Web pages', 'icon': 'globe', 'kinds': [Kind.PAGE]},
    {'value': 'website', 'label': 'Website', 'icon': 'library', 'kinds': [Kind.WEBSITE]},
    {'value': 'youtube', 'label': 'YouTube', 'icon': 'play', 'kinds': [Kind.YOUTUBE]},
    {'value': 'text', 'label': 'Text', 'icon': 'file-text', 'kinds': [Kind.TEXT]},
]
TAB_VALUES = {t['value'] for t in TABS}


class DialogContext:
    """Where the dialog was opened from, and what that changes."""

    def __init__(self, request, key: str):
        self.request, self.key = request, key or 'library'
        self.operation = None
        if self.key.startswith('op:'):
            from agents.models import Operation
            self.operation = get_object_or_404(
                Operation.objects.select_related('agent__team'),
                org=request.org, public_id=self.key[3:])
            if not request.user.has_perm('agents.edit_agent', self.operation.agent):
                raise PermissionDenied
        elif self.key != 'library':
            raise Http404

    # Scope: a library batch goes to a library; an operation's batch defaults
    # to that one agent and may go wider with the matching permission.
    def scope_options(self):
        user, org = self.request.user, self.request.org
        if self.operation is None:
            options = []
            if user.has_perm('knowledge.add_to_org_library', org):
                options.append({'value': ORG, 'label': 'Org library'})
            for team in KnowledgeService.teams_for(user, org):
                if user.has_perm('knowledge.add_to_team_library', team):
                    options.append({'value': str(team.pk), 'label': f'{team.name} library'})
            return options
        agent = self.operation.agent
        options = [{'value': 'agent', 'label': f'Only {agent.name}'}]
        if user.has_perm('knowledge.add_to_team_library', agent.team):
            options.append({'value': str(agent.team_id), 'label': f'{agent.team.name} library'})
        if user.has_perm('knowledge.add_to_org_library', org):
            options.append({'value': ORG, 'label': 'Org library'})
        return options

    def resolve_scope(self):
        """(Scope, error)."""
        if self.operation is not None and self.request.POST.get('destination') == 'agent':
            return Scope(level=Level.AGENT, agent_id=self.operation.agent_id), ''
        form = ScopeForm.from_post(self.request)
        scope, target = form.resolve(self.request.org)
        if scope is None:
            return None, form.error
        if not self.request.user.has_perm(permission_for(target), target):
            raise PermissionDenied
        return scope, ''

    def after_commit(self, sources) -> str:
        if self.operation is not None:
            from agents.operations import OperationService
            for source in sources:
                OperationService.toggle(self.operation, 'knowledge', source.pk)
            return (reverse('agents:operation', kwargs={'public_id': self.operation.public_id})
                    + '?tab=knowledge')
        destination = self.request.POST.get('destination', ORG)
        return f"{reverse('knowledge:list')}?library={destination}"


class _DialogView(OrgMemberRequiredMixin, View):

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.context = DialogContext(request, request.GET.get('context') or request.POST.get('context'))
        return super().dispatch(request, *args, **kwargs)

    def render_body(self, request, tab=None, *, error='', discovered=None, site_url='', **extra):
        tab = tab if tab in TAB_VALUES else (request.GET.get('tab') or request.POST.get('tab') or 'file')
        tab = tab if tab in TAB_VALUES else 'file'
        drafts = list(KnowledgeService.drafts(request.user, request.org, self.context.key))
        tabs = [{**t, 'count': sum(1 for d in drafts if d.kind in t['kinds'])} for t in TABS]
        options = self.context.scope_options()
        return render(request, TEMPLATE, {
            'context_key': self.context.key,
            'operation': self.context.operation,
            'tab': tab, 'tabs': tabs, 'drafts': drafts,
            'tab_drafts': [d for d in drafts if d.kind in next(t['kinds'] for t in TABS if t['value'] == tab)],
            'error': error, 'discovered': discovered, 'site_url': site_url,
            'scope_options': options,
            'destination': request.POST.get('destination') or (options[0]['value'] if options else ''),
            'all_teams': request.org.teams.order_by('name'),
            'accept': engine.ACCEPT,
            'max_mb': engine.MAX_BYTES // (1024 * 1024),
            'refresh_options': KnowledgeSource.Refresh.choices,
            **extra,
        })


class AddDialogView(_DialogView):
    def get(self, request):
        return self.render_body(request)


class AddFilesView(_DialogView):
    def post(self, request):
        errors = []
        for upload in request.FILES.getlist('files'):
            try:
                KnowledgeService.draft_file(request.org, request.user, self.context.key, upload)
            except IngestError as rejected:
                errors.append(f'{upload.name}: {rejected}')
        return self.render_body(request, 'file', error=' '.join(errors))


class AddLinksView(_DialogView):
    """One link per line — pages and videos are often pasted several at once."""

    def post(self, request):
        tab = 'youtube' if request.POST.get('tab') == 'youtube' else 'page'
        errors = []
        for url in request.POST.get('urls', '').split():
            try:
                KnowledgeService.draft_link(request.org, request.user, self.context.key, url,
                                            refresh=request.POST.get('refresh'))
            except IngestError as rejected:
                errors.append(f'{url}: {rejected}')
        return self.render_body(request, tab, error=' '.join(errors))


class DiscoverPagesView(_DialogView):
    """Lists a site's pages (Firecrawl Map) so a person picks what to read."""

    def post(self, request):
        url = request.POST.get('url', '').strip()
        try:
            pages = engine.discover_pages(url, limit=200, search=request.POST.get('search', ''))
        except IngestError as rejected:
            return self.render_body(request, 'website', error=str(rejected), site_url=url)
        return self.render_body(request, 'website', discovered=pages, site_url=url)


class AddWebsiteView(_DialogView):
    def post(self, request):
        url = request.POST.get('url', '').strip()
        try:
            KnowledgeService.draft_website(request.org, request.user, self.context.key, url,
                                           request.POST.getlist('pages'),
                                           refresh=request.POST.get('refresh'))
        except IngestError as rejected:
            return self.render_body(request, 'website', error=str(rejected), site_url=url)
        return self.render_body(request, 'website')


class AddTextView(_DialogView):
    def post(self, request):
        try:
            KnowledgeService.draft_text(request.org, request.user, self.context.key,
                                        request.POST.get('name', ''), request.POST.get('content', ''))
        except IngestError as rejected:
            return self.render_body(request, 'text', error=str(rejected),
                                    text_name=request.POST.get('name', ''),
                                    text_content=request.POST.get('content', ''))
        return self.render_body(request, 'text')


class DiscardDraftView(_DialogView):
    def post(self, request, pk):
        draft = get_object_or_404(KnowledgeSource, pk=pk, org=request.org, created_by=request.user,
                                  status=KnowledgeSource.Status.DRAFT)
        KnowledgeService.discard_draft(draft)
        return self.render_body(request)


class CommitDraftsView(_DialogView):
    def post(self, request):
        if not KnowledgeService.drafts(request.user, request.org, self.context.key).exists():
            return self.render_body(request, error='Add something first.')
        scope, error = self.context.resolve_scope()
        if scope is None:
            return self.render_body(request, error=error)
        sources = KnowledgeService.commit_drafts(request.user, request.org, self.context.key, scope)
        messages.success(request, f'Added {len(sources)} source{"s" if len(sources) != 1 else ""}. '
                                  'Reading them now.')
        response = HttpResponse()
        response['HX-Redirect'] = self.context.after_commit(sources)
        return response
