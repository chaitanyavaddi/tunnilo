"""The roster registry — agent groups, and nothing else.

A group is a name, a goal and a list of agents. It used to be a crew with a
channel, a process and a manager; all of that either belonged to the agents on
it or to the task being worked, and keeping a second copy here meant two
places to change one fact.

What is left is the one thing the registry is for: a task manager reading
"who could take this" needs to see teams, agents and the standing groupings of
agents, and a group is that third row.
"""
from django.utils.text import slugify

from agents.models import Agent, AgentGroup, AgentGroupAgent
from core.naming import AutoName
from engine.commands import CrewSpec

NEW_GROUP = 'New group'


class AgentGroupService:
    """Queries and persistence for a roster."""

    @staticmethod
    def visible_to(user, org, team=None):
        """Every roster this person may pick from. Team-scoped when a team is
        given, because the switcher is the app's main frame of reference."""
        qs = AgentGroup.objects.visible().filter(org=org)
        if team is not None:
            qs = qs.filter(team=team)
        return qs.select_related('team').prefetch_related('agents').order_by('name')

    @staticmethod
    def get(org, slug):
        return (AgentGroup.objects.filter(org=org, slug=slug)
                .select_related('team').prefetch_related('group_agents__agent').first())

    @staticmethod
    def members(group):
        """The roster, in the order somebody put it in."""
        return [link.agent for link in
                group.group_agents.select_related('agent').order_by('order')]

    @staticmethod
    def create(org, team, user, name='', goal='') -> AgentGroup:
        taken = AgentGroup.objects.filter(org=org)
        name = (name or '').strip() or AutoName.next(NEW_GROUP, taken.values_list('name', flat=True))
        slug = AutoName.unique_slug(slugify(name), taken.values_list('slug', flat=True))
        return AgentGroup.objects.create(
            org=org, team=team, name=name[:200], slug=slug,
            goal=(goal or '').strip(), created_by=user,
        )

    @staticmethod
    def update(group, *, name=None, goal=None) -> AgentGroup:
        fields = ['updated_at']
        if name is not None and name.strip():
            group.name = name.strip()[:200]
            fields.append('name')
        if goal is not None:
            group.goal = goal.strip()
            fields.append('goal')
        group.save(update_fields=fields)
        return group

    @staticmethod
    def toggle_agent(group, pk):
        """On the roster or off it. Returns None when the id was not an agent
        this group may hold — a posted id is whatever the form said."""
        if not str(pk).isdigit():
            return None
        agent = Agent.objects.visible().filter(pk=int(pk), org=group.org).first()
        if agent is None:
            return None

        existing = AgentGroupAgent.objects.filter(group=group, agent=agent)
        if existing.exists():
            existing.delete()
            return False
        AgentGroupAgent.objects.create(
            group=group, agent=agent,
            order=AgentGroupAgent.objects.filter(group=group).count(),
        )
        return True

    @staticmethod
    def delete(group):
        group.delete()

    # ── What the engine is handed ───────────────────────────────────

    @staticmethod
    def spec(group, chair=None) -> CrewSpec:
        """The roster as something the engine can run.

        Sequential unless a chair is named, which is the platform's decision
        and not the group's any more: a roster says who, a flow says how.
        """
        from engine.frames import HIERARCHICAL, SEQUENTIAL

        members = [a for a in AgentGroupService.members(group) if a.is_active]
        if chair is not None:
            members = [a for a in members if a.pk != chair.pk]
        if chair is not None and members:
            return CrewSpec(name=group.name, agents=tuple(members),
                            process=HIERARCHICAL, manager_agent=chair)
        return CrewSpec(name=group.name, agents=tuple(members), process=SEQUENTIAL)
