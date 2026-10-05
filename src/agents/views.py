"""The agent pages.

Config-first: the centre column is the agent's operations on Workspace, its
runs on the Runs tab, and everything you set lives in the right pane
(DECISIONS section 5). Config is always editable and saves itself.

Views assemble plain context and hand it to a page, which composes components
(FRONTEND.md rule 3). Anything that looks like it wants to build markup
belongs in a component instead.
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from agents.mixins import AgentPermissionRequiredMixin, OperationPermissionRequiredMixin
from agents.models import Agent, AgentFolder
from agents.operations import OperationChecks, OperationPicker, OperationService
from agents.schemas import AgentCreateSchema
from utils.view_helper import safe_path
from agents.service import AgentService
from core.mixins import OrgMemberRequiredMixin, crumbs
from engine.commands import available_models
from knowledge import files
from knowledge.access import LibraryAccess, Scope
from knowledge.files import FileRejected
from knowledge.web import LinkRejected
from knowledge.models import KnowledgeSource
from knowledge.service import KnowledgeService
from teams.service import TeamService
from tools.models import Approval, Tool

PARTIAL_CONFIG_FIELD = 'partials/agents/_config_field.html'


def _breadcrumbs(team, agent):
    """Team › Agents › Folder › Agent. The folder rung only appears when the
    agent is in one — a breadcrumb with an empty rung is worse than a short
    one."""
    rest = [('Agents', reverse('agents:list'))]
    if agent.folder_id:
        rest.append(agent.folder.name)
    rest.append(agent.name)
    return crumbs(team, *rest)


class AgentWorkspaceView(OrgMemberRequiredMixin, View):
    """No agent chosen yet. Sends you to the first one you own, or to an
    empty state that offers to make one."""

    def get(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        agent = (Agent.objects.visible_to(request.user)
                 .filter(org=request.org, team=team).order_by('name').first())
        if agent is not None:
            return redirect('agents:detail', public_id=agent.public_id)
        return render(request, 'pages/agents/empty.html', {
            'title': 'Agents', 'active': 'agents', 'team': team,
            'crumbs': crumbs(team, 'Agents'),
        })


class AgentDetailView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.view_agent'

    def get(self, request, public_id):
        agent = self.agent
        team = agent.team
        operations = list(OperationService.rows(agent))
        tab = request.GET.get('tab', 'workspace')
        # Old bookmarks used ?tab=logs.
        if tab == 'logs':
            tab = 'runs'
        if tab not in ('workspace', 'config', 'runs'):
            tab = 'workspace'
        on_runs = tab == 'runs'
        selected_session = _selected_session(request, agent) if on_runs else None
        return render(request, 'pages/agents/detail.html', {
            'title': agent.name,
            'active': 'agents',
            'active_agent_id': str(agent.public_id),
            # A bare /agents/<slug>/ has to land with the agent's folder
            # already expanded, or the sidebar shows a selected row inside a
            # closed shelf. The context processor only knows what `?open=`
            # said; this view is the one place that knows where the agent
            # actually sits.
            'open_keys': _open_keys(request, agent),
            'team': team,
            'team_label': team.name if team else 'No team',
            'agent': agent,
            'crumbs': _breadcrumbs(team, agent),
            'tab': tab,
            'stats': AgentService.stats(agent),
            'operations': operations,
            'operation_count': len(operations),
            'models': available_models(),
            'model_label': _model_label(agent.llm_model),
            'model_options': [{'value': m, 'label': _model_label(m)} for m in available_models()],
            'visibility_options': _choices(Agent.Visibility),
            'approval_options': _choices(Agent.Approvals),
            'on_off': [{'value': 'true', 'label': 'On'}, {'value': 'false', 'label': 'Off'}],
            # Runs list is fetched only on the Runs tab — Workspace does not
            # pay for a query it will not render.
            'sessions': _sessions(agent) if on_runs else [],
            'selected_session': selected_session,
            # The right pane is the test bench, always — visiting a session
            # from Runs is the one time it is swapped for that session's own
            # detail instead (AgentActivity board), so this still has to
            # exist even when nothing will render it.
            **_test_chat(request, agent),
        })


# Words that are initialisms, not words. Without this "gpt-4o" reads back as
# "Gpt 4o", which looks like a typo in a dropdown somebody is choosing from.
_ACRONYMS = {'gpt', 'ai', 'llm', 'xai', 'o1', 'o3', 'r1'}


def _choices(enum) -> list:
    """A TextChoices as the dropdown's options — value posted, label shown."""
    return [{'value': value, 'label': label} for value, label in enum.choices]


def _model_label(model_id: str) -> str:
    """"gemini/gemini-2.5-flash" as "Gemini 2.5 Flash".

    The provider prefix and the hyphens are how a model is addressed, not how
    it is read, and the Config pane is for an owner picking one rather than
    for somebody typing one.

    Split version numbers are rejoined with a dot — "claude-sonnet-4-5" is
    Claude Sonnet 4.5, and "4 5" would read as two separate numbers.
    """
    if not model_id:
        return 'Not set'

    words = []
    for part in model_id.split('/', 1)[-1].replace('-', ' ').split():
        if part.replace('.', '').isdigit() and words and words[-1].replace('.', '').isdigit():
            words[-1] = f'{words[-1]}.{part}'
        elif part.lower() in _ACRONYMS:
            words.append(part.upper())
        elif part[0].isalpha():
            words.append(part[0].upper() + part[1:])
        else:
            words.append(part)
    return ' '.join(words)


def _open_keys(request, agent):
    keys = {v for v in request.GET.get('open', '').split(',') if v}
    return keys | set(AgentService.ancestor_keys(request.org, agent))


# Who the bench pretends you are. A role rather than a named person: what an
# agent answers depends on what the asker may see, and that is the thing
# worth trying before publishing (item 3 feedback).
TEST_AS_ROLES = [
    {'value': 'you',          'label': 'You'},
    {'value': 'team_member',  'label': 'Team Member'},
    {'value': 'team_admin',   'label': 'Team Admin'},
    {'value': 'org_admin',    'label': 'Org Admin'},
]


def _test_chat(request, agent) -> dict:
    """The agent's own bench. One per person per agent, reused — a new
    conversation on every visit would make the history useless, which is the
    one thing a test bench is for."""
    from chats.services import ChatService
    chat = ChatService.for_agent(request.org, agent, request.user)
    test_as = request.GET.get('test_as', 'you')
    labels = {role['value']: role['label'] for role in TEST_AS_ROLES}
    return {
        'chat': chat,
        'chat_messages': ChatService.messages(chat),
        'test_as': test_as if test_as in labels else 'you',
        'test_as_label': labels.get(test_as, 'You'),
        'test_as_roles': TEST_AS_ROLES,
    }


def _sessions(agent, limit=100):
    """The Runs tab's list — every run for this agent (AgentActivity board)."""
    from chats.models import ChatRun
    return (ChatRun.objects.filter(agent=agent)
            .select_related('chat', 'operation', 'started_by')
            .order_by('-started_at')[:limit])


def _selected_session(request, agent):
    """Whichever row `?session=` names. Falls back to nothing rather than
    the first row — Runs opens on the list, not with a row pre-picked, so a
    stale `?session=` from a different agent can't leak a run in here."""
    session_id = request.GET.get('session', '')
    if not session_id.isdigit():
        return None
    from chats.models import ChatRun
    return (ChatRun.objects.filter(pk=session_id, agent=agent)
            .select_related('chat', 'operation', 'started_by')
            .prefetch_related('events')
            .first())


class OperationEditorView(OperationPermissionRequiredMixin, View):
    """One operation, written as a single page.

    Its own route rather than a mode of the agent page: writing instructions
    is a different job from configuring an agent, and the breadcrumb switcher
    plus prev/next only make sense when the operation is what the URL is
    about. The path is `/agents/ops/<uuid>/` so a rename never moves it and
    neighbours cannot be guessed from a sequential id.
    """
    permission_required = 'agents.view_agent'

    def get(self, request, public_id):
        agent = self.agent
        operation = self.operation
        # Legacy bake put Composio playbooks into the skill the editor shows.
        # Runtime injects that note into the prompt instead — clean on open.
        OperationService.refresh_composio_guidance(operation)
        operation.skill.refresh_from_db()

        siblings = list(OperationService.rows(agent))
        index = next((i for i, op in enumerate(siblings) if op.pk == operation.pk), 0)
        uses = OperationChecks.tool_uses(operation)

        team_apps = OperationPicker.team_apps(agent, operation, request.user)
        by_tool_id = {row['tool'].pk: row for row in team_apps}

        tools = list(operation.operation_tools.select_related('tool', 'approver'))
        for link in tools:
            # Annotated rather than queried per card: the count comes from
            # parsing the body once, and a template that asked per row would
            # parse it once per tool.
            link.uses = uses.get(link.tool.slug, 0)
            meta = by_tool_id.get(link.tool.pk)
            link.enabled_tools = meta['selected_count'] if meta else 0
            link.integration = meta['integration'] if meta else None
            link.actions_by_risk = meta['actions_by_risk'] if meta else []
            link.approval_needed = sum(
                1 for group in (meta['actions_by_risk'] if meta else [])
                for row in group['rows']
                if row['grant'].approval > Approval.TEAM_MEMBER
            ) if meta else 0

        return render(request, 'pages/operations/editor.html', {
            'title': operation.name or 'Operation',
            'active': 'agents',
            'active_agent_id': str(agent.public_id),
            'team': agent.team,
            'open_keys': _open_keys(request, agent),
            'agent': agent,
            'operation': operation,
            'siblings': siblings,
            'position': index + 1,
            'total': len(siblings),
            'prev': siblings[index - 1] if index > 0 else None,
            'next': siblings[index + 1] if index + 1 < len(siblings) else None,
            # Agents > Agent, without the team rung: this page is about the
            # operation, and a fourth crumb pushes the switcher off the end.
            'crumbs': [
                {'label': 'Agents', 'url': reverse('agents:list')},
                {'label': agent.name,
                 'url': reverse('agents:detail', kwargs={'public_id': agent.public_id})},
            ],
            'tools': tools,
            'team_apps': team_apps,
            'attached_apps': [row for row in team_apps if row.get('attached')],
            'available_apps': [row for row in team_apps if not row.get('attached')],
            'knowledge': list(operation.operation_knowledge_links.select_related('source')),
            'knowledge_available': list(
                LibraryAccess.for_agent(agent)
                .exclude(source_operations__operation=operation).order_by('level', 'name')),
            'knowledge_scopes': _upload_scopes(request.user, agent, request.org),
            'knowledge_accept': files.ACCEPT,
            'checks': OperationChecks.of(operation),
            'approval_count': sum(
                len(row.get('sensitive_in_scope') or [])
                for row in team_apps if row.get('attached')
            ),
            'references': OperationPicker.resources(operation),
            'tab': request.GET.get('tab', 'tools'),
        })


def _upload_scopes(user, agent, org):
    """Where an upload from the operation may go, narrowest first."""
    scopes = [{'value': 'agent', 'label': 'Only this agent'}]
    if user.has_perm('knowledge.add_to_team_library', agent.team):
        scopes.append({'value': 'team', 'label': f'{agent.team.name} library'})
    if user.has_perm('knowledge.add_to_org_library', org):
        scopes.append({'value': 'org', 'label': 'Org library (all teams)'})
    return scopes


class OperationAutosaveView(OperationPermissionRequiredMixin, View):
    """One field of an operation, saved on blur. Same contract as the agent
    config pane's — the field posts itself and only the save state swaps."""
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation = self.operation
        # Whichever control posted. Its `name` is the field, the same way the
        # agent config pane works — no separate "field" parameter to keep in
        # step with the markup. `markdown` was missing here even though
        # OperationService.autosave has taken it from the start — the
        # instructions editor had nothing posting it, so a save could only
        # ever arrive as body_html.
        saved = [f for f in ('name', 'description', 'markdown', 'body_html') if f in request.POST]
        if saved:
            OperationService.autosave(operation, **{f: request.POST[f] for f in saved})
        return render(request, PARTIAL_CONFIG_FIELD,
                      {'field': saved[0] if saved else '', 'saved': bool(saved)})


class OperationPromptView(OperationPermissionRequiredMixin, View):
    """Superuser-only: the exact SKILL.md CrewAI would get for this operation.

    Expands {{tool:…}} references and appends runtime tool guidance
    (never shown in the authoring editor), so debugging “what did the model
    see?” does not require a live run.
    """
    permission_required = 'agents.view_agent'

    def get(self, request, public_id):
        if not request.user.is_superuser:
            raise PermissionDenied
        from agents.composio_guidance import strip_from_skill
        from agents.operations import OperationReferences
        from engine.adapters.crewai_adapter import operation_to_markdown

        operation = self.operation
        # Clean legacy bake so the editor and this modal stay consistent after
        # the first eye-open on a polluted operation.
        strip_from_skill(operation)
        operation.skill.refresh_from_db()
        body = OperationReferences.render(
            operation.org, operation.skill.markdown_body or '')
        prompt = operation_to_markdown(operation, body)
        return render(request, 'partials/operations/_prompt_modal_body.html', {
            'operation': operation,
            'prompt': prompt,
        })


class AgentConfigAutosaveView(AgentPermissionRequiredMixin, View):
    """One field, saved on change or blur.

    Returns the field's own partial rather than the whole pane: a pane that
    re-renders on every keystroke steals the caret from whatever you are
    typing in next.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        # Whichever allowlisted field the request carries. htmx sends exactly
        # the control that changed, so its `name` IS the field — no separate
        # "field" parameter to keep in step with the markup, which is the
        # arrangement that silently saved nothing.
        agent, saved = self.agent, []
        for field in AgentService.config_fields():
            if field in request.POST:
                agent = AgentService.autosave(agent, field, request.POST[field])
                saved.append(field)
        return render(request, PARTIAL_CONFIG_FIELD, {
            'agent': agent, 'field': saved[0] if saved else '', 'saved': bool(saved),
        })


class AgentPublishView(AgentPermissionRequiredMixin, View):
    """The one primary action on the page. Publishing makes the agent
    available in its Slack channels; unpublishing returns it to draft. The
    test chat works in both states (DECISIONS section 5).

    A live agent with unpublished changes has to hit this same button and
    stay live — "Publish changes" re-affirms live and clears
    `needs_republish`, it does not toggle to draft. Only a live agent with
    nothing pending unpublishes; the button already says which one it is
    about to do (see pages/agents/detail.html), this just has to agree.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        agent = self.agent
        if agent.is_live and not agent.needs_republish:
            agent.unpublish()
        else:
            agent.publish()
        return redirect('agents:detail', public_id=agent.public_id)


class AgentDeleteView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.delete_agent'

    def post(self, request, public_id):
        self.agent.delete()
        return redirect('agents:list')


class AgentDraftCreateView(OrgMemberRequiredMixin, View):
    """A nameless draft, made in one click and opened where it will be
    written."""

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise Http404('You need to be on a team first')
        folder = _folder_from(request, team)
        agent = AgentService.create_draft(request.org, team, request.user, folder)
        return redirect('agents:detail', public_id=agent.public_id)


class AgentCreateView(OrgMemberRequiredMixin, View):
    """The New agent modal: name, role and goal up front rather than a
    nameless draft — AgentCreateSchema's own docstring already called this
    "basic-info modal only", it just had nothing rendering it yet."""

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise Http404('You need to be on a team first')
        data = AgentCreateSchema.from_post(request)
        if not data.is_valid():
            return redirect(_back(request))
        agent = AgentService.create_agent(request.org, team, request.user, data,
                                          folder=_folder_from(request, team))
        return redirect('agents:detail', public_id=agent.public_id)


def _folder_from(request, team):
    folder_id = request.POST.get('folder')
    if not folder_id:
        return None
    return AgentFolder.objects.filter(
        pk=folder_id, team=team, owner=request.user).first()


class AgentMoveView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        AgentService.move(self.agent, _folder_from(request, self.agent.team))
        return redirect('agents:detail', public_id=self.agent.public_id)


# ── Folders ──────────────────────────────────────────────────────────

class AgentFolderCreateView(OrgMemberRequiredMixin, View):
    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise Http404('You need to be on a team first')
        AgentService.create_folder(request.org, team, request.user)
        return redirect(_back(request))


class AgentFolderRenameView(OrgMemberRequiredMixin, View):
    def post(self, request, folder_id):
        folder = _own_folder(request, folder_id)
        AgentService.rename_folder(folder, request.POST.get('name', ''))
        return redirect(_back(request))


class AgentFolderDeleteView(OrgMemberRequiredMixin, View):
    def post(self, request, folder_id):
        AgentService.delete_folder(_own_folder(request, folder_id))
        return redirect(_back(request))


def _back(request):
    """Wherever the sidebar's folder controls were used from — every page
    carries them (DECISIONS: the sidebar is inside a team, not just the
    Agents page), so a bare `agents:list` here used to bounce a rename typed
    from the Tasks page over to Agents instead of back to Tasks."""
    return safe_path(request.POST.get('back', '')) or reverse('agents:list')


def _own_folder(request, folder_id):
    """A folder id in a URL is whatever was typed. Scoped to the person who
    owns it, not merely to the org."""
    folder = AgentFolder.objects.filter(
        pk=folder_id, org=request.org, owner=request.user).first()
    if folder is None:
        raise Http404('No such folder')
    return folder


# ── Operations ───────────────────────────────────────────────────────

class OperationToolAttachView(OperationPermissionRequiredMixin, View):
    """Attach apps (default) or optional action pins to this operation.

    Per-platform: `mode=app` attaches the whole toolkit (search). Otherwise
    posted IntegrationTool ids become pinned `action_slugs`. Empty pins detach.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation = self.operation
        action_ids = request.POST.getlist('action')
        toolkit_slug = (request.POST.get('toolkit') or '').strip()
        mode = (request.POST.get('mode') or '').strip()
        if toolkit_slug:
            OperationService.sync_platform_actions(
                operation, toolkit_slug, action_ids, mode=mode)
        elif action_ids:
            OperationService.sync_actions(operation, action_ids)
        return redirect(
            f"{reverse('agents:operation', kwargs={'public_id': operation.public_id})}?tab=tools",
        )


class OperationKnowledgeAttachView(OperationPermissionRequiredMixin, View):
    """Attach a library document to this operation, or detach it.

    Only documents this agent's team may use can be attached — the same rule
    the run enforces (knowledge.access). Detaching is always allowed.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation = self.operation
        result = OperationService.toggle(operation, 'knowledge', request.POST.get('source', ''))
        if result is None:
            messages.error(request, 'That document is not available to this agent.')
        return redirect(_knowledge_tab(operation))


class OperationKnowledgeUploadView(OperationPermissionRequiredMixin, View):
    """Upload a document straight from the operation, and attach it.

    "Only this agent" is the default. Putting it in the team's or the org's
    library instead needs the same permission the Library page asks for.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation, agent = self.operation, self.agent
        where = request.POST.get('scope', 'agent')
        if where == 'team':
            scope, target, perm = Scope(level=Level.TEAM, team_id=agent.team_id), agent.team, \
                'knowledge.add_to_team_library'
        elif where == 'org':
            scope, target, perm = Scope(level=Level.ORG), request.org, 'knowledge.add_to_org_library'
        else:
            scope, target, perm = Scope(level=Level.AGENT, agent_id=agent.pk), agent, 'agents.edit_agent'
        if not request.user.has_perm(perm, target):
            raise PermissionDenied

        upload = request.FILES.get('file')
        url = request.POST.get('url', '').strip()
        content = request.POST.get('content', '').strip()
        name = request.POST.get('name', '').strip()
        if upload is None and not url and not (name and content):
            messages.error(request, 'Upload a file or add a link.')
            return redirect(_knowledge_tab(operation))
        try:
            if upload is None and url:
                source = KnowledgeService.create_link(
                    request.org, request.user, url=url, scope=scope, name=name)
            else:
                source = KnowledgeService.create(
                    request.org, request.user, name=name, scope=scope, content=content,
                    upload=upload)
        except (FileRejected, LinkRejected) as rejected:
            messages.error(request, str(rejected))
            return redirect(_knowledge_tab(operation))

        OperationService.toggle(operation, 'knowledge', source.pk)
        if upload is not None and not source.extracted_text:
            messages.warning(request, f'"{source.name}" is attached, but no text could be read from it.')
        return redirect(_knowledge_tab(operation))


Level = KnowledgeSource.Level


def _knowledge_tab(operation):
    return f"{reverse('agents:operation', kwargs={'public_id': operation.public_id})}?tab=knowledge"


class OperationCreateView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation = OperationService.create(
            self.agent, request.user, name=request.POST.get('name', ''))
        return redirect('agents:operation', public_id=operation.public_id)


class OperationToggleView(AgentPermissionRequiredMixin, View):
    """Turning an operation off is not an everyday action, so it lives in the
    row's three-dot menu rather than as an inline switch (DECISIONS 4)."""
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation = OperationService.open(self.agent, request.POST.get('slug', ''))
        if operation is None:
            raise Http404('No such operation')
        OperationService.set_enabled(operation, not operation.is_enabled)
        return redirect('agents:detail', public_id=self.agent.public_id)


class OperationDeleteView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, public_id):
        operation = OperationService.open(self.agent, request.POST.get('slug', ''))
        if operation is None:
            raise Http404('No such operation')
        OperationService.delete(operation)
        return redirect('agents:detail', public_id=self.agent.public_id)
