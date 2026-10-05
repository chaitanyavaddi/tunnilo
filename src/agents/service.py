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

_VISIBILITY_ICON = {
    Agent.Visibility.PRIVATE: 'lock',
    Agent.Visibility.TEAM: 'users',
    Agent.Visibility.ORGANIZATION: 'building',
}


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
            key=f'{PREFIX}{agent.public_id}',
            kind='item',
            label=agent.name,
            # `slug` on the node is the opaque id used for selected-state and
            # drag-move — the URL no longer carries the name slug.
            slug=str(agent.public_id),
            url=reverse('agents:detail', kwargs={'public_id': agent.public_id}),
            badge='Draft' if agent.status == Agent.Status.DRAFT else '',
            avatar_seed=agent.name,
            draggable='agent',
            folder_id=agent.folder_id,
            icon=_VISIBILITY_ICON.get(agent.visibility, 'lock'),
            icon_title=agent.get_visibility_display(),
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
    def assignable_grouped(org, user, team=None):
        """(folder_rows, loose, others) for a picker that assigns work rather
        than navigates — the task create modal, a routine step. Shaped around
        real Agent rows rather than core.foldering.Node, because a picker
        posts an agent's pk and Node never carries one (it is built for
        sidebar links, which need a slug and a url, not an id to submit).

        Folders are per-owner (AgentFolder.owner), so "folder organised"
        here means *this person's* shelves — there is no team-wide folder to
        organise everyone else's agents by, which is why `others` is flat.
        """
        mine = list(AgentService.get_agents(org, user=user).filter(owner=user, team=team)
                    if team is not None else
                    AgentService.get_agents(org, user=user).filter(owner=user))
        folders = AgentService.folders(org, user, team)
        shelved_ids = set()
        folder_rows = []
        for folder in folders:
            agents = [a for a in mine if a.folder_id == folder.pk]
            if agents:
                shelved_ids.update(a.pk for a in agents)
                folder_rows.append((folder.name, agents))
        loose = [a for a in mine if a.pk not in shelved_ids]

        others_qs = AgentService.get_agents(org, user=user).exclude(owner=user)
        others = list(others_qs.filter(team=team) if team is not None else others_qs)

        all_agents = [a for _, agents in folder_rows for a in agents] + loose + others
        AgentService._attach_capabilities(all_agents)
        return folder_rows, loose, others

    @staticmethod
    def _attach_capabilities(agents, limit=3):
        """Tags each agent with `.capability_names`/`.capability_more` — its
        enabled operations, so a picker can answer "what can this one
        actually do?" without sending the person to the agent's own page.

        One query for the whole list rather than one per agent: a picker can
        show a few dozen names at once, and N+1 there is the kind of slowdown
        that only shows up once a team has more than a handful of agents.
        """
        from agents.models import Operation
        ids = [a.pk for a in agents]
        if not ids:
            return
        rows = (Operation.objects.filter(agent_id__in=ids, is_enabled=True)
                .order_by('agent_id', 'order', 'name')
                .values('agent_id', 'name'))
        by_agent = {}
        for row in rows:
            by_agent.setdefault(row['agent_id'], []).append(row['name'])
        for agent in agents:
            names = by_agent.get(agent.pk, [])
            agent.capability_names = names[:limit]
            agent.capability_more = max(0, len(names) - limit)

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
    def ancestor_keys(org, agent):
        """Branch keys that must be open for `agent` to be visible — so a
        bare /agents/<uuid>/ URL lands with its branch already expanded even
        when ?open= says nothing about it."""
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
    def create_agent(org, team, user, data, folder=None):
        slug = AutoName.unique_slug(
            slugify(data.name), Agent.objects.filter(org=org).values_list('slug', flat=True))
        return Agent.objects.create(
            org=org,
            team=team,
            owner=user,
            folder=folder,
            name=data.name,
            slug=slug,
            role=data.role,
            goal=data.goal,
            visibility=data.visibility,
            created_by=user,
        )

    # Every field the Config pane is allowed to write, and the cap on each.
    # An allowlist rather than setattr on whatever was posted: this endpoint
    # takes a field name straight off the wire, and without this the same URL
    # that saves a goal would happily flip is_internal.
    CONFIG_FIELDS = {
        'name':      200,
        'role':      200,
        'goal':      None,
        'backstory': None,
        'llm_model': 100,
    }
    CONFIG_CHOICES = {
        'visibility': Agent.Visibility,
        'approvals':  Agent.Approvals,
    }
    CONFIG_SWITCHES = ('direct_messages', 'reply_without_mention')

    @staticmethod
    def config_fields() -> tuple:
        """Every field the Config pane may write, in one place.

        The pane sends a control's own `name`, so this list and the markup
        agree by construction rather than by a "field" parameter somebody has
        to remember to set.
        """
        return (*AgentService.CONFIG_FIELDS, *AgentService.CONFIG_CHOICES,
                *AgentService.CONFIG_SWITCHES)

    @staticmethod
    def autosave(agent, field: str, value):
        """One field, written on change or blur (DECISIONS section 5).

        Config is always editable and saves itself — read-only config with an
        Edit button was tried and dropped (DECISIONS section 4). So this is
        the only write path the pane has, and it is the one that has to be
        careful about what it will accept.

        The slug is deliberately not writable. It is what every chat and task
        already linked to this agent resolves through, and renaming a thing
        should not silently detach it from everything that uses it.
        """
        if field in AgentService.CONFIG_FIELDS:
            limit = AgentService.CONFIG_FIELDS[field]
            text = str(value or '').strip()
            if limit:
                text = text[:limit]
            # A name is the one field that may not be emptied: it is the
            # agent's handle everywhere it appears.
            if field == 'name' and not text:
                return agent
            setattr(agent, field, text)

        elif field in AgentService.CONFIG_CHOICES:
            allowed = {v for v, _ in AgentService.CONFIG_CHOICES[field].choices}
            if value not in allowed:
                return agent
            setattr(agent, field, value)

        elif field in AgentService.CONFIG_SWITCHES:
            setattr(agent, field, str(value).lower() in ('1', 'true', 'on', 'yes'))

        else:
            return agent

        update_fields = [field, 'updated_at']
        if agent.is_live and not agent.needs_republish:
            agent.needs_republish = True
            update_fields.append('needs_republish')
        agent.save(update_fields=update_fields)
        return agent

    @staticmethod
    def update_agent(agent, data):
        agent.name       = data.name
        agent.role       = data.role
        agent.goal       = data.goal
        agent.backstory  = data.backstory
        agent.llm_model  = data.llm_model
        agent.visibility = data.visibility
        agent.status     = data.status
        agent.save()
        return agent

    @staticmethod
    def stats(agent) -> dict:
        """Counts shown on the agent header's muted meta line.

        Operations already sit in the plum pill next to the name; tasks and
        routine runs trail the role as ·-separated text. The old three
        cards under the header were dropped as redundant.
        """
        from chats.models import ChatRun
        from tasks.models import TaskAgent

        return {
            'tasks': {'value': TaskAgent.objects.filter(agent=agent).count()},
            'runs': {'value': ChatRun.objects.filter(agent=agent).count()},
        }
