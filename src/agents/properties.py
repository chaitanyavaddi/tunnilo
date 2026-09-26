"""The agent's property panel — the Notion-style list beside the page.

One module decides what a property *is*: its icon, its label, how its current
value reads, and — for the editable ones — what may be picked and how a pick
is written. The template then renders rows without knowing anything about
agents, and the update view writes without a branch per field.

Editable here means "changed without opening a form". Everything that needs
prose — the goal, the backstory, an operation's steps — is written on its own
surface, not here.
"""
from dataclasses import dataclass, field

from django.conf import settings

from agents.models import Agent


@dataclass(frozen=True)
class Option:
    value: str
    label: str
    tone: str = 'muted'


@dataclass
class Property:
    """One row. `options` empty means read-only — the template shows the value
    and nothing else, which is the right answer for "created by"."""
    key: str
    label: str
    icon: str
    value: str
    tone: str = 'muted'
    options: list = field(default_factory=list)
    href: str = ''
    muted: bool = False

    @property
    def editable(self):
        return bool(self.options)


STATUS_TONE     = {'active': 'success', 'draft': 'muted', 'inactive': 'muted', 'archived': 'muted'}
VISIBILITY_TONE = {'public': 'accent', 'private': 'muted'}


class AgentProperties:

    # Only these may be written from the panel. A posted field name is checked
    # against this rather than setattr'd, so the endpoint can never be talked
    # into writing `is_internal` or `org_id`.
    EDITABLE = ('status', 'visibility', 'llm_model', 'team')

    @staticmethod
    def of(agent):
        """Every row, in the order they read best: what it is, then what it
        runs on, then who it belongs to."""
        from teams.models import Team

        # `group_memberships` is the reverse of AgentGroupAgent.agent —
        # AgentGroup.group_agents is the other end and belongs to the group.
        group_names = ', '.join(
            m.group.name for m in
            agent.group_memberships.select_related('group').order_by('group__name'))

        return [
            Property(
                key='status', label='Status', icon='circle-check',
                value=agent.get_status_display(),
                tone=STATUS_TONE.get(agent.status, 'muted'),
                options=[Option(v, l, STATUS_TONE.get(v, 'muted'))
                         for v, l in Agent.Status.choices],
            ),
            Property(
                key='visibility', label='Visibility', icon='lock',
                value=agent.get_visibility_display(),
                tone=VISIBILITY_TONE.get(agent.visibility, 'muted'),
                options=[Option(v, l, VISIBILITY_TONE.get(v, 'muted'))
                         for v, l in Agent.Visibility.choices],
            ),
            Property(
                key='llm_model', label='Model', icon='sparkle',
                value=AgentProperties._model_label(agent.llm_model), tone='accent',
                options=[Option(value, label, 'accent')
                         for value, label in settings.LLM_MODEL_CHOICES],
            ),
            Property(
                key='team', label='Team', icon='users',
                value=agent.team.name if agent.team else 'No team',
                options=[Option(str(t.pk), t.name)
                         for t in Team.objects.filter(org=agent.org).order_by('name')],
            ),
            Property(
                key='groups', label='Groups', icon='users-round',
                value=group_names or 'Not in a group', muted=not group_names,
            ),
            Property(
                key='owner', label='Owner', icon='user',
                value=agent.owner.display_name if agent.owner else 'Unassigned',
                muted=agent.owner is None,
            ),
            Property(
                key='created_at', label='Created', icon='calendar',
                value=agent.created_at.strftime('%b %d, %Y'), muted=True,
            ),
        ]

    @staticmethod
    def _model_label(value):
        """The configured label, falling back to the raw value so an agent
        pinned to a model the deployment no longer lists still reads as
        something rather than blank."""
        return dict(settings.LLM_MODEL_CHOICES).get(value, value or 'Default')

    @staticmethod
    def apply(agent, field_name, value):
        """Write one property. Returns whether anything changed, so the caller
        can stay quiet when a pick was the value already set."""
        if field_name not in AgentProperties.EDITABLE:
            return False

        if field_name == 'team':
            from teams.models import Team
            # Scoped to the agent's own org: a posted id is whatever the form
            # said, not whatever the person may reach.
            team = Team.objects.filter(pk=value, org=agent.org).first() if str(value).isdigit() else None
            if team is None or team.pk == agent.team_id:
                return False
            agent.team = team
            agent.save(update_fields=['team', 'updated_at'])
            return True

        allowed = {
            'status': dict(Agent.Status.choices),
            'visibility': dict(Agent.Visibility.choices),
            'llm_model': dict(settings.LLM_MODEL_CHOICES),
        }[field_name]
        if value not in allowed or getattr(agent, field_name) == value:
            return False

        setattr(agent, field_name, value)
        agent.save(update_fields=[field_name, 'updated_at'])
        return True
