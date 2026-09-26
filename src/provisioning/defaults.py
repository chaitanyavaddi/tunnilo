from django.utils.text import slugify

from agents.models import Agent, AgentGroup, AgentGroupAgent, Operation
from chats.events import GroupEvents
from provisioning import blueprints
from provisioning.models import CrewDefinition
from skills.models import Skill
from teams.models import Team, TeamMember


class PlatformDefaults:
    """The agents, skills, crews and group every org gets for free.

    All of it is `is_internal`: real rows, so they run on exactly the same
    machinery as anything a user builds, and invisible everywhere a user picks
    from a list. Editing them is an org-admin or superuser job — which is the
    whole reason they are rows rather than hardcoded prompts.

    This is not orchestration. It runs when a team is created and when the
    seed command is run, never while a request is in flight, and it changes
    for entirely different reasons than the flow does.
    """

    @staticmethod
    def task_manager(org):
        """One per org. Agent.team is required by the model, not because this
        role belongs to any one team, so it always pins to the org's first
        team rather than varying by whichever request triggered it (Agent.slug
        is unique per org, so a second team's calls would otherwise collide)."""
        team = Team.objects.filter(org=org).order_by('pk').first()
        if team is None:
            return None
        return PlatformDefaults._agent_from(org, team, blueprints.TASK_MANAGER)

    @staticmethod
    def team_manager(team):
        """One per team. The team's own (already unique per org) slug is what
        keeps these apart under Agent's per-org slug uniqueness."""
        return PlatformDefaults._agent_from(
            team.org, team, blueprints.TEAM_MANAGER.for_team(team))

    @staticmethod
    def crew(org, key: str) -> CrewDefinition:
        """This org's brief for one platform crew, created from the factory
        setting the first time it is asked for.

        Materialised rather than read from the module, because a definition
        nobody can see is a definition nobody can tune: the row has to exist
        before an admin can open it.
        """
        blueprint = blueprints.BY_KEY[key]
        definition, _ = CrewDefinition.objects.get_or_create(
            org=org, key=key,
            defaults=dict(
                name=blueprint.name,
                goal=blueprint.goal,
                instruction=blueprint.instruction,
                expected_output=blueprint.expected_output,
            ),
        )
        return definition

    @staticmethod
    def crews(org):
        """Every platform crew's definition for this org, in journey order."""
        return [PlatformDefaults.crew(org, crew.key) for crew in blueprints.PLATFORM_CREWS]

    @staticmethod
    def platform_agents(org):
        """The org's own agents — a task manager, a staff chief, one manager
        per team."""
        PlatformDefaults.task_manager(org)
        PlatformDefaults.staff_chief(org)
        for team in Team.objects.filter(org=org):
            PlatformDefaults.team_manager(team)
        return list(Agent.objects.filter(org=org, is_internal=True)
                    .select_related('team').order_by('slug'))

    @staticmethod
    def staff_chief(org):
        """One per org, and the only platform agent whose job is talking to
        people rather than about work. Pinned to the first team for the same
        reason the task manager is: Agent.team is required by the model, not
        because the role belongs to any one team."""
        team = Team.objects.filter(org=org).order_by('pk').first()
        if team is None:
            return None
        return PlatformDefaults._agent_from(org, team, blueprints.STAFF_CHIEF)

    @staticmethod
    def introduction_group(org):
        """Every team manager in the org, as one roster.

        A real group rather than a crew assembled on the fly, because routing
        needs somewhere to send the request — a ticket is assigned to an agent
        or to a group, and "answer this yourself" is not one of those. Internal,
        so it never appears in a list anyone picks from.
        """
        chief = PlatformDefaults.staff_chief(org)
        if chief is None:
            return None

        teams = list(Team.objects.filter(org=org).order_by('pk'))
        group, created = AgentGroup.objects.get_or_create(
            org=org, slug=blueprints.INTRODUCTION_GROUP_SLUG,
            defaults=dict(
                team=teams[0],
                name='Introductions',
                goal=PlatformDefaults.crew(org, CrewDefinition.Key.INTRODUCTION).goal,
                is_internal=True,
            ),
        )
        if created:
            GroupEvents.created(group)
        else:
            # Routing chooses this group by reading its goal, so the goal has
            # to follow the definition an admin edits — get_or_create would
            # otherwise leave the first one it ever wrote in place forever.
            goal = PlatformDefaults.crew(org, CrewDefinition.Key.INTRODUCTION).goal
            if group.goal != goal:
                group.goal = goal
                group.save(update_fields=['goal', 'updated_at'])
        # Rebuilt on every call, so a team added later is introduced too.
        for order, team in enumerate(teams):
            manager = PlatformDefaults.team_manager(team)
            if manager is not None:
                AgentGroupAgent.objects.get_or_create(
                    group=group, agent=manager, defaults={'order': order})
        return group

    @staticmethod
    def is_introduction_group(group) -> bool:
        return bool(group) and group.is_internal and group.slug == blueprints.INTRODUCTION_GROUP_SLUG

    @staticmethod
    def teams_for(org, user):
        """Every team this person belongs to in this org — the membership the
        default group is assembled from."""
        if user is None:
            return list(Team.objects.filter(org=org).order_by('pk')[:1])
        team_ids = TeamMember.objects.filter(team__org=org, user=user).values_list('team_id', flat=True)
        teams = list(Team.objects.filter(pk__in=team_ids).order_by('pk'))
        return teams or list(Team.objects.filter(org=org).order_by('pk')[:1])

    @staticmethod
    def routing_roster(org, user=None):
        """The roster a request is routed *by*: the Task Manager plus a
        manager for every team this person is on.

        Rebuilt on every call so joining a team shows up immediately rather
        than at the next sign-up.
        """
        manager = PlatformDefaults.task_manager(org)
        if manager is None:
            return None

        teams = PlatformDefaults.teams_for(org, user)
        slug = slugify(f'routing-{user.pk}') if user is not None else 'routing'
        group, created = AgentGroup.objects.get_or_create(
            org=org, slug=slug,
            defaults=dict(
                team=teams[0],
                name=f'{user.display_name}’s routing' if user else 'Routing',
                goal=PlatformDefaults.crew(org, CrewDefinition.Key.ROUTING).goal,
                is_internal=True,
                created_by=user,
            ),
        )
        if created:
            GroupEvents.created(group, actor=user)
        PlatformDefaults._sync_roster(group, manager, teams)
        return group

    @staticmethod
    def _agent_from(org, team, blueprint) -> Agent:
        agent, created = Agent.objects.get_or_create(
            org=org, slug=blueprint.slug,
            defaults=dict(
                team=team,
                name=blueprint.name,
                is_internal=True,
                status=Agent.Status.ACTIVE,
                visibility=Agent.Visibility.PUBLIC,
                role=blueprint.role,
                goal=blueprint.goal,
                backstory=blueprint.backstory,
            ),
        )
        if created and blueprint.playbook:
            # This agent's own copy of the standard playbook — not a shared FK
            # to one template row, so customizing it never touches any other
            # org's or team's manager.
            PlatformDefaults._attach_playbook(agent, f'{blueprint.name} playbook',
                                              blueprint.playbook)
        return agent

    @staticmethod
    def _sync_roster(group, manager, teams):
        roster = [manager, *[PlatformDefaults.team_manager(team) for team in teams]]
        for order, agent in enumerate(a for a in roster if a is not None):
            AgentGroupAgent.objects.get_or_create(
                group=group, agent=agent, defaults={'order': order})

    @staticmethod
    def _attach_playbook(agent, name, markdown):
        """A manager's standing instructions, as its one operation.

        Every agent's abilities are operations now, platform-owned ones
        included — a second shape for "what this agent does" would be one more
        thing to keep in step for no gain.
        """
        skill = Skill.objects.create(
            org=agent.org,
            name=name[:64],
            slug=f'{agent.slug}-playbook',
            description=f'{name} — platform default, editable by an admin.',
            markdown_body=markdown,
            status=Skill.Status.PUBLISHED,
            is_internal=True,
        )
        Operation.objects.create(
            org=agent.org, agent=agent, name=name[:200],
            slug=f'{agent.slug}-playbook', skill=skill,
        )
        return skill
