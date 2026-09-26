from django.conf import settings
from django.contrib import messages
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.text import slugify
from django.views import View

from agents.mixins import AgentPermissionRequiredMixin
from agents.models import AgentFolder
from agents.operations import TOOL, OperationService
from agents.overview import AgentOverview
from agents.properties import AgentProperties
from agents.rail import rail_ctx
from agents.schemas import AgentCreateSchema, AgentEditSchema
from agents.service import AgentService
from chats.services import ChatRunService, ChatService
from core.mixins import OrgMemberRequiredMixin
from engine.commands import available_models, memory_configured, missing_credential
from knowledge.models import KnowledgeSource
from knowledge.service import KnowledgeService
from tasks.models import TunnelTask
from teams.service import TeamService
from tools.models import Tool
from tools.service import ToolService
from utils.view_helper import htmx, redirect_to

TEMPLATE_WORKSPACE = 'pages/agents/agent_workspace.html'
TEMPLATE_CREATE    = 'pages/agents/agent_create.html'

PARTIAL_OPERATIONS = 'partials/agents/operations.html'
PARTIAL_RESOURCES  = 'partials/agents/operation_resources.html'

# Whitelists for the query-string view state — anything unrecognised falls
# back to the default rather than 404ing, so a hand-edited URL degrades
# gracefully instead of breaking.
#
# Work is what the agent can be asked to do and what it does on a schedule;
# Deployment is where it can be reached from and on what terms; Logs is why a
# run failed. Identity is written on its own surface, from the ⋯ menu.
TABS = ('work', 'deployment', 'identity', 'logs')


def _pick(value, allowed):
    return value if value in allowed else allowed[0]


def _workspace_ctx(request, agent=None):
    """Everything the agent workspace needs. All view state (open branches,
    tab, open operation, search) is read from the query string, so the page is
    fully reconstructable from its URL."""
    org  = request.org
    team = TeamService.get_current_team(org, request.user)

    return {
        'agent': agent,
        'data': agent,
        'team': team,
        # Resolved by slug rather than created on demand: this is a GET, and
        # the call it replaced wrote a row on every page render.
        'team_manager': AgentService.team_manager(org, team),
        **rail_ctx(request, team, agent=agent),
        'tab': _pick(request.GET.get('tab'), TABS),
        **_operation_ctx(request, agent),
        **_overview_ctx(agent),
        **_properties_ctx(agent),
        'model_choices': available_models(agent.llm_model if agent else None,
                                          choices=settings.LLM_MODEL_CHOICES),
        # Whether the deployment can run memory at all, so the inspector can
        # disable the toggle instead of offering a switch that does nothing.
        'memory_configured': memory_configured(),
        **_chat_ctx(request, agent),
    }


def _operation_ctx(request, agent):
    """The Work tab's table, and the operation open in the editor if any.
    `?op=` rides in the query string like every other bit of view state, so an
    open operation is a URL."""
    if agent is None:
        return {'operations': [], 'operation': None, 'operation_body': '',
                'operation_resources': None}

    operation = OperationService.open(agent, request.GET.get('op', ''))
    return {
        'operations': OperationService.rows(agent),
        'operation': operation,
        'operation_body': operation.skill.markdown_body if operation else '',
        'operation_resources': _resource_ctx(agent.org, operation),
    }


def _resource_ctx(org, operation):
    """What the open operation may reach — the rail beside the editor, and
    the list the `{{` picker reads.

    Every tool and source the org has, each flagged with whether this
    operation is allowed it, so attaching and referencing are the same list
    seen twice rather than two lists that can disagree.
    """
    if operation is None:
        return None
    on = OperationService.attached(operation)
    return {
        'tools': [(tool, tool.pk in on[TOOL]) for tool in ToolService.get_tools(org)],
        'knowledge': [(source, source.pk in on['knowledge'])
                      for source in KnowledgeService.get_sources(org)],
    }


def _overview_ctx(agent):
    """Everything the Deployment tab answers: what this agent has done lately,
    how reliably, and what it is plugged into."""
    if agent is None:
        return {'recent_tasks': [], 'routines': [], 'activity': None,
                'reliability': None, 'platforms': [], 'agent_groups': [],
                'recent_chats': [], 'agent_events': []}
    assigned = TunnelTask.objects.filter(agent=agent)
    return {
        'recent_tasks': list(assigned.order_by('-created_at')[:5]),
        # A routine is a ticket carrying a cron — see tasks.models.TunnelTask.
        'routines': list(assigned.exclude(cron_expression='')
                         .order_by('next_run_at', '-created_at')[:40]),
        'activity': AgentOverview.activity(agent),
        'reliability': AgentOverview.reliability(agent),
        'platforms': AgentOverview.platforms(agent),
        'agent_groups': AgentOverview.groups(agent),
        'recent_chats': AgentOverview.recent_chats(agent),
        'agent_events': AgentOverview.events(agent),
    }


def _properties_ctx(agent):
    """The right-hand property panel. Its editable fields are the ones a
    person changes without wanting to open a form — everything else about an
    agent is written on its own surface."""
    return {'properties': AgentProperties.of(agent) if agent else None}


def _chat_ctx(request, agent):
    """Test-bench state. Which conversation is open rides in ?chat=<id> like
    every other bit of view state, so a specific one is deep-linkable."""
    if agent is None:
        return {'chats': [], 'active_chat': None, 'chat_messages': [],
                'run_chat': None, 'llm_credential_missing': None,
                'agent_meta': None, 'agent_runs': []}

    chats = list(ChatService.direct_chats(agent))
    raw_id = request.GET.get('chat', '')
    active = None
    if raw_id.isdigit():
        active = next((c for c in chats if c.pk == int(raw_id)), None)
    if active is None and chats:
        active = chats[0]

    return {
        'chats': chats,
        'active_chat': active,
        # Set by AgentRunView, which seeds the opening message and hands it
        # here to be started: running is a stream, and the POST that opened it
        # could not hold one while redirecting.
        'run_chat': active if active and str(request.GET.get('run', '')) == str(active.pk) else None,
        'chat_messages': ChatService.messages(active),
        # Surfaced before the user types, rather than only failing on send.
        'llm_credential_missing': missing_credential(agent.llm_model or 'openai/gpt-4o'),
        'agent_meta': ChatRunService.agent_meta(agent),
        'agent_runs': ChatRunService.recent_runs(agent),
    }


class AgentWorkspaceView(OrgMemberRequiredMixin, View):
    """/agents/ — the browser with nothing selected yet."""

    def get(self, request):
        return render(request, TEMPLATE_WORKSPACE, _workspace_ctx(request))


class AgentDetailView(AgentPermissionRequiredMixin, View):
    """/agents/<slug>/ — same shell, one agent selected. GET renders, POST
    saves (Save draft / Publish both land here with an `action` field)."""
    permission_required = 'agents.view_agent'

    def get(self, request, agent_slug):
        return render(request, TEMPLATE_WORKSPACE, _workspace_ctx(request, self.agent))

    def post(self, request, agent_slug):
        if not request.user.has_perm('agents.edit_agent', self.agent):
            messages.error(request, "You don't have permission to edit this agent")
            return redirect_to(request, self._url(request))

        data = AgentEditSchema.from_post(request)
        if not data.is_valid():
            ctx = _workspace_ctx(request, self.agent)
            ctx['data'] = data
            return render(request, TEMPLATE_WORKSPACE, ctx)

        AgentService.update_agent(self.agent, data)

        action = request.POST.get('action', 'save')
        if action == 'publish':
            self.agent.publish()
            messages.success(request, f'"{self.agent.name}" published')
        elif action == 'unpublish':
            self.agent.unpublish()
            messages.success(request, f'"{self.agent.name}" moved back to draft')
        else:
            messages.success(request, 'Saved')

        return redirect_to(request, self._url(request))

    def _url(self, request):
        """Preserve the caller's view state across the post-save redirect."""
        base = reverse('agents:detail', kwargs={'agent_slug': self.agent.slug})
        qs = request.GET.urlencode()
        return f'{base}?{qs}' if qs else base


# ── Operations ───────────────────────────────────────────────────────

class OperationMixin(AgentPermissionRequiredMixin):
    """Loads the operation named by `?op=` (GET) or `op` (POST), scoped to the
    agent — a slug in a request is whatever was typed, not whatever the
    person may reach."""
    permission_required = 'agents.edit_agent'

    def operation(self, request):
        slug = request.POST.get('op') or request.GET.get('op') or ''
        operation = OperationService.open(self.agent, slug)
        if operation is None:
            raise Http404('No such operation')
        return operation

    def _editor_url(self, operation=None):
        base = reverse('agents:detail', kwargs={'agent_slug': self.agent.slug})
        return f'{base}?op={operation.slug}' if operation else base


class OperationCreateView(OperationMixin, View):
    """A new operation, made in one click and opened where it will be
    written."""

    def post(self, request, agent_slug):
        operation = OperationService.create(self.agent, request.user)
        return redirect_to(request, self._editor_url(operation))


class OperationSaveView(OperationMixin, View):
    """Where every keystroke in the operation editor ends up, a second or two
    later. Answers JSON, not markup: the editor already shows what it wrote,
    and swapping the document out from under a cursor is the one thing an
    autosave must never do."""

    def post(self, request, agent_slug):
        operation = self.operation(request)
        OperationService.autosave(
            operation,
            name=request.POST.get('name'),
            description=request.POST.get('description'),
            markdown=request.POST.get('markdown'),
        )
        return JsonResponse({
            'name': operation.name,
            'saved_at': operation.updated_at.isoformat(),
        })


class OperationToggleView(OperationMixin, View):
    """An operation switched on or off. Answers with the table rather than a
    redirect: flipping five operations should not be five page loads, and the
    row you just changed should stay under the cursor."""

    def post(self, request, agent_slug):
        operation = self.operation(request)
        OperationService.set_enabled(operation, request.POST.get('on') == 'true')
        return render(request, PARTIAL_OPERATIONS, {
            'agent': self.agent, **_operation_ctx(request, self.agent),
        })


class OperationDeleteView(OperationMixin, View):
    def post(self, request, agent_slug):
        OperationService.delete(self.operation(request))
        messages.success(request, 'Operation removed')
        return redirect_to(request, self._editor_url())


class OperationResourceToggleView(OperationMixin, View):
    """A tool or a knowledge source, allowed to one operation or taken from
    it. Scoped to the operation, not the agent: what a listicle may reach is
    not what a case study may."""

    def post(self, request, agent_slug):
        operation = self.operation(request)
        OperationService.toggle(operation, request.POST.get('kind', ''),
                                request.POST.get('pk', ''))
        return render(request, PARTIAL_RESOURCES, {
            'agent': self.agent, 'operation': operation,
            'operation_resources': _resource_ctx(request.org, operation),
        })


class OperationResourceCreateView(OperationMixin, View):
    """A tool or a source, made from the panel beside the instructions.

    Here rather than on a page of its own because this is where the need
    arises: you are writing what the operation should do, you reach for
    something it does not have yet, and a trip to another screen is where that
    thought gets lost. Attached to the operation as it is made — asking twice
    would be the same question.
    """

    def post(self, request, agent_slug):
        operation = self.operation(request)
        kind = request.POST.get('kind', '')
        name = (request.POST.get('name', '') or '').strip()
        if not name:
            messages.error(request, 'Give it a name first')
        elif kind == TOOL:
            row = ToolService.create_inline(request.org, request.user, name,
                                            request.POST.get('description', ''))
            OperationService.toggle(operation, TOOL, row.pk)
        else:
            row = KnowledgeService.create_inline(request.org, request.user, name,
                                                 request.POST.get('content', ''))
            OperationService.toggle(operation, 'knowledge', row.pk)

        return render(request, PARTIAL_RESOURCES, {
            'agent': self.agent, 'operation': operation,
            'operation_resources': _resource_ctx(request.org, operation),
        })


# ── The agent itself ─────────────────────────────────────────────────

class AgentIdentityAutosaveView(AgentPermissionRequiredMixin, View):
    """Where every keystroke in the Identity tab ends up. Answers JSON for
    the same reason the operation editor does."""
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        AgentService.autosave_identity(
            self.agent,
            name=request.POST.get('name', ''),
            role=request.POST.get('role', ''),
            goal_html=request.POST.get('goal_html', ''),
            backstory_html=request.POST.get('backstory_html', ''),
        )
        return JsonResponse({
            'name': self.agent.name,
            'saved_at': self.agent.updated_at.isoformat(),
        })


class AgentRunView(AgentPermissionRequiredMixin, View):
    """The Run button. Opens a fresh conversation and sets the agent going
    against its own goal — a standing instruction is exactly what a goal is,
    so "run" needs no typed message to mean something.

    The turn itself is kicked off by the chat pane on arrival (?run=), not
    here: running is a stream, and a POST that redirects cannot hold one open.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        agent = self.agent
        goal = (agent.goal or '').strip()
        if not goal:
            messages.error(request, f'Give {agent.name} a goal first — there is nothing to run yet.')
            return redirect_to(request, f'{self._base()}?tab=identity')

        chat = ChatService.for_agent(request.org, agent, request.user,
                                     title=f'Run · {agent.name}')
        ChatService.add_user_message(chat, goal, user=request.user)
        return redirect_to(request, f'{self._base()}?chat={chat.pk}&run={chat.pk}')

    def _base(self):
        return reverse('agents:detail', kwargs={'agent_slug': self.agent.slug})


class AgentPropertyUpdateView(AgentPermissionRequiredMixin, View):
    """One property, changed from the panel beside the page.

    Answers with the panel itself rather than a redirect: picking a model
    should not reload a chat that is mid-scroll. What may be written is
    AgentProperties.EDITABLE's business, not this view's.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        AgentProperties.apply(self.agent, request.POST.get('field', ''),
                              request.POST.get('value', ''))
        self.agent.refresh_from_db()
        return render(request, 'partials/agents/properties.html', {
            'agent': self.agent,
            'properties': AgentProperties.of(self.agent),
            'agent_meta': ChatRunService.agent_meta(self.agent),
            # Whichever top row is showing sits outside the swap target, so
            # without this its status badge and Publish button would go stale.
            'operation': OperationService.open(self.agent, request.POST.get('op', '')),
            'oob': True,
        })


class AgentCreateView(OrgMemberRequiredMixin, View):
    """Basic-info modal target — lands on the detail page to configure the rest."""

    def get(self, request):
        return render(request, TEMPLATE_CREATE)

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if not team:
            messages.error(request, 'You need to be on a team before creating an agent')
            return redirect_to(request, reverse('agents:list'))

        data = AgentCreateSchema.from_post(request)
        if not data.is_valid():
            return render(request, TEMPLATE_CREATE, {'data': data})

        if AgentService.name_taken(request.org, data.name):
            messages.error(request, f'"{data.name}" already exists')
            return render(request, TEMPLATE_CREATE, {'data': data})

        agent = AgentService.create_agent(request.org, team, request.user, data)
        messages.success(request, f'"{agent.name}" created')
        return redirect_to(request, reverse('agents:detail', kwargs={'agent_slug': agent.slug}))


class AgentDeleteView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.delete_agent'

    def post(self, request, agent_slug):
        self.agent.delete()
        messages.success(request, 'Agent deleted')
        return redirect_to(request, reverse('agents:list'))


class AgentDraftCreateView(OrgMemberRequiredMixin, View):
    """"New agent" from a `+`: a draft with a placeholder name, opened
    straight away so the person names it where they will configure it.

    `folder_id` is how a folder's own `+` files it on that shelf as it is
    made, rather than making it loose and asking for a drag.
    """

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            messages.error(request, 'You need to be on a team before creating an agent')
            return redirect_to(request, reverse('agents:list'))
        agent = AgentService.create_draft(
            request.org, team, request.user,
            folder=_own_folder(request, request.POST.get('folder_id', '')))
        return redirect_to(request, reverse('agents:detail', kwargs={'agent_slug': agent.slug}))


class AgentFolderCreateView(OrgMemberRequiredMixin, View):
    """A shelf, made in one click from the `+` menu and named for you.

    No modal and no name field: naming a folder before you have put anything
    in it is a decision nobody wants to make, and renaming is a click away.
    """

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            messages.error(request, 'You need to be on a team before creating a folder')
            return redirect_to(request, reverse('agents:list'))
        folder = AgentService.create_folder(request.org, team, request.user)
        # Straight into rename: a folder named "New folder" is a folder nobody
        # has finished making.
        return redirect_to(request, f'{reverse("agents:list")}'
                                    f'?rename={AgentService.folder_key(folder)}')


class AgentFolderRenameView(OrgMemberRequiredMixin, View):
    """A folder's name, typed in place in the sidebar."""

    def post(self, request, folder_id):
        folder = _own_folder(request, folder_id)
        if folder is None:
            raise Http404
        AgentService.rename_folder(folder, request.POST.get('name', ''))
        return redirect_to(request, reverse('agents:list'))


class AgentFolderDeleteView(OrgMemberRequiredMixin, View):
    """Removes the shelf, never what was on it — Agent.folder is SET_NULL, so
    the agents inside fall back to the root."""

    def post(self, request, folder_id):
        folder = _own_folder(request, folder_id)
        if folder is None:
            raise Http404
        AgentService.delete_folder(folder)
        messages.success(request, 'Folder removed')
        return redirect_to(request, reverse('agents:list'))


class AgentMoveView(AgentPermissionRequiredMixin, View):
    """Where a drag ends. Answers JSON because the drop already moved the row
    on screen — the page is not reloading to find out whether it worked."""
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        raw = request.POST.get('folder_id', '')
        folder = _own_folder(request, raw)
        if raw.isdigit() and folder is None:
            return JsonResponse({'ok': False, 'error': 'No such folder'}, status=404)
        AgentService.move(self.agent, folder)
        return JsonResponse({'ok': True, 'folder_id': folder.pk if folder else None})


def _own_folder(request, folder_id):
    """A posted id is whatever the form said, not whatever they own."""
    raw = str(folder_id or '')
    if not raw.isdigit():
        return None
    return AgentFolder.objects.filter(
        pk=int(raw), org=request.org, owner=request.user).first()
