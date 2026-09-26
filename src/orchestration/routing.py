from agents.models import AgentGroup
from chats.services import ChatService
from core.conversation import MessageKind
from flows.commands import Decision, FlowContext, FlowStep, StepResult
from orchestration.crews import TaskRoutingCrew
from provisioning.defaults import PlatformDefaults
from tasks.service import TunnelTaskService

# Said when the managers cannot place a request. Deliberately says what to do
# next: a request turned away with no route forward is the one outcome worse
# than a wrong guess.
NOWHERE_TO_PUT_IT = (
    "I couldn't work out who should take this — none of the teams I can see "
    'does this kind of work. Reply with more detail, or name the agent or '
    'group you want, and I will try again.'
)


class RoutingStep(FlowStep):
    """Step A — find the request an owner.

    The Task Manager and every team manager the requester sits under convene
    as one crew — real CrewAI coworkers with real delegation, not a tool of
    ours — and pick a single agent, a whole group, or nobody.

    The conversation already exists: the ticket was born with it, opening with
    the ask itself. So routing writes into it rather than opening anything,
    which is why a requester who said more while this was deciding does not
    lose what they said.

    Routing is not mandatory. A request no team is for is declined in words,
    because an answer from an agent whose goal does not cover the question
    costs the requester more than being told plainly that this is not
    something the platform does.
    """

    name = 'routing'

    def applies_to(self, context: FlowContext) -> bool:
        return context.task.agent_id is None and context.task.group_id is None

    def run(self, context: FlowContext) -> StepResult:
        task = context.task
        chat = context.chat or task.chat
        if chat is None:
            return StepResult.blocked('This request has no conversation attached.')

        crew = TaskRoutingCrew(task, chat=chat)
        targets = crew.targets()
        if not targets:
            return StepResult.blocked(
                'There are no active agents or groups to route this to. '
                'Publish an agent, then reply here.')

        requested = targets.named(task.raw_text or task.title)
        if requested is not None:
            # A target the requester named themselves wins outright, and costs
            # no kickoff.
            name = self._name_of(requested)
            self._announce(task, chat, requested, f'You asked for {name}, so it is with them.')
            self._bind(context, chat, requested)
            return StepResult.go(f'Handed to {name}, as asked.')

        outcome = crew.kickoff()
        target, reasoning = self._resolve(Decision.parse(outcome.reply), targets)
        if target is None:
            return StepResult.blocked(reasoning or NOWHERE_TO_PUT_IT)

        self._announce(task, chat, target, reasoning, outcome)
        self._bind(context, chat, target)
        return StepResult.go(reasoning)

    def _bind(self, context, chat, target):
        is_group = isinstance(target, AgentGroup)
        context.bind(
            chat=chat,
            agent=None if is_group else target,
            group=target if is_group else None,
        )

    def _name_of(self, target) -> str:
        return target.handle if isinstance(target, AgentGroup) else target.name

    def _announce(self, task, chat, target, reasoning, outcome=None):
        """Records the assignment, then has the Task Manager say why it
        landed there — in that order, so the message the requester reads is
        already true of the ticket it is about."""
        if isinstance(target, AgentGroup):
            TunnelTaskService.route_to_group(task, target)
        else:
            TunnelTaskService.route_to_agent(task, target)

        manager = PlatformDefaults.task_manager(task.org)
        if outcome is not None and outcome.turns:
            ChatService.add_assistant_message(
                chat, outcome.deliberation, agent=manager,
                kind=MessageKind.THINKING, task=task, payload=outcome.payload)
        ChatService.add_assistant_message(
            chat, reasoning, agent=manager, kind=MessageKind.MESSAGE, task=task)

    def _resolve(self, data, targets):
        """(target, what to say). A target of None is a decline, and the
        second half is then the decline itself — the crew's own words where it
        gave any, since it knows what it looked at."""
        kind = str(data.get('target') or '')
        said = str(data.get('reasoning') or '').strip()
        if kind == 'none':
            return None, said or NOWHERE_TO_PUT_IT

        target = targets.resolve(kind, data.get('id'))
        if target is None:
            return None, NOWHERE_TO_PUT_IT
        return target, said or f'Handed to {self._name_of(target)}.'
