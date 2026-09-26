from django.urls import reverse
from django.utils.text import slugify

from agents.constants import TEAM_MANAGER_SLUG
from agents.models import Agent, AgentFolder
from core.foldering import FolderTree, Node, PeopleTree
from core.html_text import HtmlToMarkdown
from core.naming import AutoName

# What a `+` menu makes before anyone has typed a name. Renamed on the agent's
# own page, which is where the person lands straight after.
NEW_AGENT = 'New agent'
NEW_FOLDER = 'New folder'

# Keys for this tree's rows, kept apart from the group tree's because expand
# state is one shared list in the query string.
PREFIX = 'a-'


class AgentService:
    @staticmethod
    def get_agents(org, user=None):
        """Every agent one person may see. `user` is optional only so the
        org-wide callers (admin-ish listings) keep working — pass it wherever
        the list is being shown *to* somebody, or private agents leak."""
        qs = Agent.objects.visible_to(user) if user is not None else Agent.objects.visible()
        return qs.filter(org=org).select_related('team', 'owner', 'folder').order_by('name')

    # ── Sidebar ─────────────────────────────────────────────────────
    # Two trees, one shape: the person's own agents in their own folders, and
    # everyone else's grouped by who owns them. Expand state travels in
    # ?open=, so every key here is stable and URL-safe.

    @staticmethod
    def _node(agent) -> Node:
        return Node(
            key=f'{PREFIX}{agent.slug}',
            kind='item',
            label=agent.name,
            slug=agent.slug,
            url=reverse('agents:detail', kwargs={'agent_slug': agent.slug}),
            badge='Draft' if agent.status == Agent.Status.DRAFT else '',
            avatar_seed=agent.name,
            draggable='agent',
            folder_id=agent.folder_id,
        )

    @staticmethod
    def _folder_node(folder) -> Node:
        """A shelf, and the three things it offers on hover."""
        return Node(
            key='', kind='folder', label=folder.name, icon='folder',
            add_url=reverse('agents:create_draft'), add_post=True,
            add_label=f'New agent in {folder.name}',
            rename_url=reverse('agents:folder_rename', kwargs={'folder_id': folder.pk}),
            delete_url=reverse('agents:folder_delete', kwargs={'folder_id': folder.pk}),
        )

    @staticmethod
    def folders(org, user, team=None):
        qs = AgentFolder.objects.filter(org=org, owner=user)
        return qs.filter(team=team) if team is not None else qs

    @staticmethod
    def mine(org, user, team=None, query=''):
        """This person's own agents, on their own shelves."""
        agents = AgentService.get_agents(org, user=user).filter(owner=user)
        if team is not None:
            agents = agents.filter(team=team)
        if query:
            agents = agents.filter(name__icontains=query)
        return FolderTree.build(
            AgentService.folders(org, user, team), agents,
            node_of=AgentService._node, folder_node=AgentService._folder_node,
            prefix=PREFIX)

    @staticmethod
    def others(org, user, team=None, query=''):
        """Everyone else on the team, flat, each opening onto their own
        folders and agents. Visibility still decides what is in there — a
        private agent belongs to one person and appears for nobody else."""
        agents = AgentService.get_agents(org, user=user).exclude(owner=user)
        if team is not None:
            agents = agents.filter(team=team)
        if query:
            agents = agents.filter(name__icontains=query)
        return PeopleTree.build(
            agents,
            folders_of=lambda owner_id: AgentFolder.objects.filter(org=org, owner_id=owner_id),
            node_of=AgentService._node,
            prefix=PREFIX,
            label_of=lambda owner: (owner.name or owner.email) if owner else 'Unassigned',
            seed_of=lambda owner: owner.email if owner else 'unassigned',
        )

    @staticmethod
    def shelves(org, user, team=None, query=''):
        """(folders, loose agents) — what the sidebar draws.

        Split rather than one mixed list, because the sidebar draws the two
        differently: a folder is a disclosure that may be empty and say so,
        and a loose agent is just a row. One list with a `kind` on each node
        made every template that touched it branch on that kind first.
        """
        agents = AgentService.get_agents(org, user=user).filter(owner=user)
        if team is not None:
            agents = agents.filter(team=team)
        if query:
            agents = agents.filter(name__icontains=query)

        tree = FolderTree.build(
            AgentService.folders(org, user, team), agents,
            node_of=AgentService._node, folder_node=AgentService._folder_node,
            prefix=PREFIX)
        return ([n for n in tree if n.kind == 'folder'],
                [n for n in tree if n.kind != 'folder'])

    @staticmethod
    def ancestor_keys(org, agent_slug):
        """Branch keys that must be open for `agent_slug` to be visible — so a
        bare /agents/<slug>/ URL lands with its branch already expanded even
        when ?open= says nothing about it."""
        agent = Agent.objects.filter(org=org, slug=agent_slug).select_related('folder').first()
        if agent is None:
            return []
        keys = [f'{PREFIX}p-{agent.owner_id or 0}']
        if agent.folder_id:
            keys += [f'{PREFIX}f-{agent.folder_id}',
                     f'{PREFIX}{agent.owner_id or 0}-f-{agent.folder_id}']
        return keys

    @staticmethod
    def create_folder(org, team, user) -> AgentFolder:
        return AgentFolder.objects.create(
            org=org, team=team, owner=user,
            name=AutoName.next(NEW_FOLDER, AgentService.folders(org, user).values_list('name', flat=True)),
        )

    @staticmethod
    def rename_folder(folder, name: str) -> AgentFolder:
        """An empty name is a cancelled rename, not a nameless folder."""
        name = (name or '').strip()
        if name and name != folder.name:
            folder.name = name[:200]
            folder.save(update_fields=['name'])
        return folder

    @staticmethod
    def folder_key(folder) -> str:
        """This folder's row in the rail — what a redirect names when it wants
        the row opened for renaming."""
        return FolderTree.key_for(folder.pk, PREFIX)

    @staticmethod
    def delete_folder(folder):
        """The agents on the shelf outlive it — the FK is SET_NULL, so they
        fall back to the root rather than being deleted with their shelf."""
        folder.delete()

    @staticmethod
    def create_draft(org, team, user, folder=None) -> Agent:
        """A nameless agent, made in one click from the `+` menu.

        Draft and private on purpose: it has no role and no goal yet, so it
        must not be routable or visible to anyone until its owner has said
        what it is for.
        """
        name = AutoName.next(
            NEW_AGENT,
            Agent.objects.filter(org=org, owner=user).values_list('name', flat=True))
        # Slug uniqueness is asked separately, and org-wide: a name is renamed
        # freely while a slug stays put, so a free name is no proof of a free
        # slug — and Agent.slug is unique per org, not per owner.
        slug = AutoName.unique_slug(
            slugify(name), Agent.objects.filter(org=org).values_list('slug', flat=True))
        return Agent.objects.create(
            org=org, team=team, owner=user, created_by=user,
            name=name, slug=slug,
            role='', goal='', folder=folder,
            status=Agent.Status.DRAFT,
            visibility=Agent.Visibility.PRIVATE,
        )

    @staticmethod
    def move(agent, folder) -> Agent:
        """Onto a shelf, or back to the root when `folder` is None."""
        agent.folder = folder
        agent.save(update_fields=['folder', 'updated_at'])
        return agent

    @staticmethod
    def team_manager(org, team):
        """The team's own manager agent, by the slug PlatformDefaults gives
        it. Resolved by slug rather than through orchestration on purpose:
        this runs on a page render, and the old call created the agent as a
        side effect of a GET."""
        if team is None:
            return None
        return Agent.objects.filter(org=org, slug=f'{TEAM_MANAGER_SLUG}-{team.slug}').first()

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return Agent.objects.filter(org=org, slug=slugify(name)).exists()

    @staticmethod
    def create_agent(org, team, user, data):
        return Agent.objects.create(
            org=org,
            team=team,
            owner=user,
            name=data.name,
            slug=slugify(data.name),
            role=data.role,
            goal=data.goal,
            visibility=data.visibility,
            created_by=user,
        )

    @staticmethod
    def autosave_identity(agent, *, name, role, goal_html, backstory_html):
        """One keystroke-driven write from the Identity tab.

        The slug is deliberately left alone: it is what every chat, group and
        task already linked to this agent resolves through, and renaming a
        thing should not silently detach it from everything that uses it.
        """
        agent.name = (name or '').strip()[:200] or agent.name
        agent.role = (role or '').strip()[:200]
        agent.goal_html = goal_html or ''
        agent.backstory_html = backstory_html or ''
        agent.goal = HtmlToMarkdown.convert(agent.goal_html)
        agent.backstory = HtmlToMarkdown.convert(agent.backstory_html)
        agent.save(update_fields=['name', 'role', 'goal', 'goal_html',
                                  'backstory', 'backstory_html', 'updated_at'])
        return agent

    @staticmethod
    def update_agent(agent, data):
        agent.name               = data.name
        agent.role               = data.role
        agent.goal               = data.goal
        agent.backstory          = data.backstory
        agent.llm_model          = data.llm_model
        agent.visibility         = data.visibility
        agent.status             = data.status
        agent.allow_delegation   = data.allow_delegation
        agent.memory_enabled     = data.memory_enabled
        agent.verbose            = data.verbose
        agent.cache_enabled      = data.cache_enabled
        agent.save()
        return agent
