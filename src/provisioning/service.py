from agents.models import Agent, Operation
from provisioning import blueprints
from provisioning.defaults import PlatformDefaults
from provisioning.models import CrewDefinition


class PlatformService:
    """Reading and editing what the platform says on an org's behalf.

    Everything here already existed as rows — the managers are Agents, their
    playbooks are Operations, the briefs are CrewDefinitions — so this is a
    view onto them, not a second copy. `PlatformDefaults` is what makes sure
    they are there to be read.
    """

    @staticmethod
    def agents(org):
        return PlatformDefaults.platform_agents(org)

    @staticmethod
    def agent(org, slug):
        """Provisions first, for the same reason `crew` does: an org whose
        managers have never been asked for has none, and a page that 404s on
        them would be reporting its own laziness as a missing row."""
        PlatformDefaults.platform_agents(org)
        return Agent.objects.filter(org=org, slug=slug, is_internal=True).first()

    @staticmethod
    def crews(org):
        return PlatformDefaults.crews(org)

    @staticmethod
    def crew(org, key):
        if key not in CrewDefinition.Key.values:
            return None
        return PlatformDefaults.crew(org, key)

    @staticmethod
    def update_agent(agent, data):
        agent.role = data.role
        agent.goal = data.goal
        agent.backstory = data.backstory
        agent.llm_model = data.llm_model or agent.llm_model
        agent.save(update_fields=['role', 'goal', 'backstory', 'llm_model', 'updated_at'])
        return agent

    @staticmethod
    def update_crew(definition, data):
        definition.name = data.name
        definition.goal = data.goal
        definition.instruction = data.instruction
        definition.expected_output = data.expected_output
        definition.save(update_fields=['name', 'goal', 'instruction',
                                       'expected_output', 'updated_at'])
        return definition

    @staticmethod
    def reset_crew(definition):
        """Back to the factory setting in `provisioning.blueprints`.

        Worth having because the expected_output is a contract the step reads:
        an edit that breaks the JSON shape stops the crew being understood,
        and the way back should not be a support ticket.
        """
        blueprint = blueprints.BY_KEY[definition.key]
        definition.name = blueprint.name
        definition.goal = blueprint.goal
        definition.instruction = blueprint.instruction
        definition.expected_output = blueprint.expected_output
        definition.save(update_fields=['name', 'goal', 'instruction',
                                       'expected_output', 'updated_at'])
        return definition

    @staticmethod
    def refresh_crews(org):
        """Put every crew brief back to the factory setting.

        The rows are deliberately sticky — an org's tuning must survive a
        deploy — but that cuts both ways: a brief written before a new option
        existed never mentions it, so the crew reading it cannot choose it.
        This is the way back, for a deploy that adds one.
        """
        return [PlatformService.reset_crew(definition)
                for definition in PlatformDefaults.crews(org)]

    @staticmethod
    def playbooks(agent):
        """A platform manager's own operations — its playbook, and anything
        an admin has added beside it."""
        return (Operation.objects.filter(agent=agent)
                .select_related('skill').order_by('order', 'name'))
