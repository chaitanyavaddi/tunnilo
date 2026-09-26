"""The agent pages.

Config-first: the centre column is the agent's operations and its recent runs,
and everything you set lives in the right pane (DECISIONS section 5). There
are no Workspace / Logs / Configuration tabs in the centre any more, and no
read-only config with an Edit button — config is always editable and saves
itself.

Views assemble plain context and hand it to a page, which composes components
(FRONTEND.md rule 3). Anything that looks like it wants to build markup
belongs in a component instead.
"""
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from agents.mixins import AgentPermissionRequiredMixin
from agents.models import Agent, AgentFolder
from agents.operations import OperationChecks, OperationPicker, OperationService
from agents.service import AgentService
from core.mixins import OrgMemberRequiredMixin, crumbs
from engine.commands import available_models
from teams.service import TeamService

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
            return redirect('agents:detail', agent_slug=agent.slug)
        return render(request, 'pages/agents/empty.html', {
            'title': 'Agents', 'active': 'agents', 'team': team,
            'crumbs': crumbs(team, 'Agents'),
        })


class AgentDetailView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.view_agent'

    def get(self, request, agent_slug):
        agent = self.agent
        team = agent.team
        operations = list(OperationService.rows(agent))
        return render(request, 'pages/agents/detail.html', {
            'title': agent.name,
            'active': 'agents',
            'active_agent_slug': agent.slug,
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
            'stats': AgentService.stats(agent),
            'operations': operations,
            'operation_count': len(operations),
            'runs': _recent_runs(agent),
            'models': available_models(),
            'model_label': _model_label(agent.llm_model),
            'model_options': [{'value': m, 'label': _model_label(m)} for m in available_models()],
            'visibility_options': _choices(Agent.Visibility),
            'approval_options': _choices(Agent.Approvals),
            'on_off': [{'value': 'true', 'label': 'On'}, {'value': 'false', 'label': 'Off'}],
            # The Test chat tab needs somewhere to send to. Only opened when
            # that tab is actually showing, so merely looking at an agent's
            # config does not create a conversation nobody had.
            **(_test_chat(request, agent) if request.GET.get('pane') == 'test' else {}),
            'pane': request.GET.get('pane', 'config'),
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
    return keys | set(AgentService.ancestor_keys(request.org, agent.slug))


def _test_chat(request, agent) -> dict:
    """The agent's own bench. One per person per agent, reused — a new
    conversation on every visit would make the history useless, which is the
    one thing a test bench is for."""
    from chats.services import ChatService
    chat = ChatService.for_agent(request.org, agent, request.user)
    return {'chat': chat, 'chat_messages': ChatService.messages(chat)}


def _recent_runs(agent, limit=6):
    """The Recent runs card. Empty is the normal state for a draft, and the
    card says so rather than showing an empty table."""
    from chats.models import ChatRun
    return (ChatRun.objects.filter(agent=agent)
            .select_related('chat', 'operation', 'started_by')
            .order_by('-started_at')[:limit])


class OperationEditorView(AgentPermissionRequiredMixin, View):
    """One operation, written as a single page.

    Its own route rather than a mode of the agent page: writing instructions
    is a different job from configuring an agent, and the breadcrumb switcher
    plus prev/next only make sense when the operation is what the URL is
    about.
    """
    permission_required = 'agents.view_agent'

    def get(self, request, agent_slug, operation_slug):
        agent = self.agent
        operation = OperationService.open(agent, operation_slug)
        if operation is None:
            raise Http404('No such operation')

        siblings = list(OperationService.rows(agent))
        index = next((i for i, op in enumerate(siblings) if op.pk == operation.pk), 0)
        uses = OperationChecks.tool_uses(operation)

        tools = list(operation.operation_tools.select_related('tool', 'approver'))
        for link in tools:
            # Annotated rather than queried per card: the count comes from
            # parsing the body once, and a template that asked per row would
            # parse it once per tool.
            link.uses = uses.get(link.tool.slug, 0)

        return render(request, 'pages/operations/editor.html', {
            'title': operation.name or 'Operation',
            'active': 'agents',
            'active_agent_slug': agent.slug,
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
                 'url': reverse('agents:detail', kwargs={'agent_slug': agent.slug})},
            ],
            'tools': tools,
            'knowledge': list(operation.operation_knowledge_links.select_related('source')),
            'checks': OperationChecks.of(operation),
            'references': OperationPicker.resources(operation),
            'tab': request.GET.get('tab', 'tools'),
        })


class OperationAutosaveView(AgentPermissionRequiredMixin, View):
    """One field of an operation, saved on blur. Same contract as the agent
    config pane's — the field posts itself and only the save state swaps."""
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug, operation_slug):
        operation = OperationService.open(self.agent, operation_slug)
        if operation is None:
            raise Http404('No such operation')
        # Whichever control posted. Its `name` is the field, the same way the
        # agent config pane works — no separate "field" parameter to keep in
        # step with the markup.
        saved = [f for f in ('name', 'description', 'body_html') if f in request.POST]
        if saved:
            OperationService.autosave(operation, **{f: request.POST[f] for f in saved})
        return render(request, PARTIAL_CONFIG_FIELD,
                      {'field': saved[0] if saved else '', 'saved': bool(saved)})


class AgentConfigAutosaveView(AgentPermissionRequiredMixin, View):
    """One field, saved on change or blur.

    Returns the field's own partial rather than the whole pane: a pane that
    re-renders on every keystroke steals the caret from whatever you are
    typing in next.
    """
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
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
    test chat works in both states (DECISIONS section 5)."""
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        agent = self.agent
        if agent.is_live:
            agent.unpublish()
        else:
            agent.publish()
        return redirect('agents:detail', agent_slug=agent.slug)


class AgentDeleteView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.delete_agent'

    def post(self, request, agent_slug):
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
        return redirect('agents:detail', agent_slug=agent.slug)


def _folder_from(request, team):
    folder_id = request.POST.get('folder')
    if not folder_id:
        return None
    return AgentFolder.objects.filter(
        pk=folder_id, team=team, owner=request.user).first()


class AgentMoveView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        AgentService.move(self.agent, _folder_from(request, self.agent.team))
        return redirect('agents:detail', agent_slug=agent_slug)


# ── Folders ──────────────────────────────────────────────────────────

class AgentFolderCreateView(OrgMemberRequiredMixin, View):
    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if team is None:
            raise Http404('You need to be on a team first')
        AgentService.create_folder(request.org, team, request.user)
        return redirect('agents:list')


class AgentFolderRenameView(OrgMemberRequiredMixin, View):
    def post(self, request, folder_id):
        folder = _own_folder(request, folder_id)
        AgentService.rename_folder(folder, request.POST.get('name', ''))
        return redirect('agents:list')


class AgentFolderDeleteView(OrgMemberRequiredMixin, View):
    def post(self, request, folder_id):
        AgentService.delete_folder(_own_folder(request, folder_id))
        return redirect('agents:list')


def _own_folder(request, folder_id):
    """A folder id in a URL is whatever was typed. Scoped to the person who
    owns it, not merely to the org."""
    folder = AgentFolder.objects.filter(
        pk=folder_id, org=request.org, owner=request.user).first()
    if folder is None:
        raise Http404('No such folder')
    return folder


# ── Operations ───────────────────────────────────────────────────────

class OperationCreateView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        operation = OperationService.create(self.agent, request.user)
        return redirect('agents:operation', agent_slug=agent_slug,
                        operation_slug=operation.slug)


class OperationToggleView(AgentPermissionRequiredMixin, View):
    """Turning an operation off is not an everyday action, so it lives in the
    row's three-dot menu rather than as an inline switch (DECISIONS 4)."""
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        operation = OperationService.open(self.agent, request.POST.get('slug', ''))
        if operation is None:
            raise Http404('No such operation')
        OperationService.set_enabled(operation, not operation.is_enabled)
        return redirect('agents:detail', agent_slug=agent_slug)


class OperationDeleteView(AgentPermissionRequiredMixin, View):
    permission_required = 'agents.edit_agent'

    def post(self, request, agent_slug):
        operation = OperationService.open(self.agent, request.POST.get('slug', ''))
        if operation is None:
            raise Http404('No such operation')
        OperationService.delete(operation)
        return redirect('agents:detail', agent_slug=agent_slug)
