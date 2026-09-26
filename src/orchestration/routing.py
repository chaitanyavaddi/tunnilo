from chats.services import ChatService
from core.conversation import MessageKind
from flows.commands import Decision, FlowContext, FlowStep, StepResult
from orchestration.crews import TaskRoutingCrew
from provisioning.defaults import PlatformDefaults
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService

# Said when the managers cannot place a request. Deliberately says what to do
# next: a request turned away with no route forward is the one outcome worse
# than a wrong guess.
NOWHERE_TO_PUT_IT = (
    "I couldn't work out who should take this — none of the teams I can see "
    'does this kind of work. Reply with more detail, or name the agent you '
    'want, and I will try again.'
)


class RoutingStep(FlowStep):
    """Step A — find the request an owner.

    The Task Manager and every team manager the requester sits under convene
    as one crew — real CrewAI coworkers with real delegation, not a tool of
    ours — and answer with one agent, several agents, "this is a question
    about the place", or nobody.

    Only runs when the requester did not assign anyone themselves. A person
    who picked their own agents has already made this decision, and re-making
    it for them is the platform overruling the user.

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
        return not context.task.is_routed and context.task.kind == TunnelTask.Kind.WORK

    def run(self, context: FlowContext) -> StepResult:
        task = context.task
        chat = context.chat or task.chat
        if chat is None:
            return StepResult.blocked('This request has no conversation attached.')

        crew = TaskRoutingCrew(task, chat=chat)
        targets = crew.targets()
        if not targets:
            return StepResult.blocked(
                'There are no active agents to route this to. '
                'Publish an agent, then reply here.')

        requested = targets.named(task.raw_text or task.title)
        if requested is not None:
            # An agent the requester named themselves wins outright, and costs
            # no kickoff.
            self._assign(context, chat, [requested],
                         f'You asked for {requested.name}, so it is with them.')
            return StepResult.go(f'Handed to {requested.name}, as asked.')

        outcome = crew.kickoff()
        data = Decision.parse(outcome.reply)
        said = str(data.get('reasoning') or '').strip()
        target = str(data.get('target') or '')

        if target == 'introduction':
            # A question about the place, not work to plan. Recorded on the
            # ticket so a follow-up reply days later still lands in the
            # introduction step rather than being planned as a job.
            task.kind = TunnelTask.Kind.INTRODUCTION
            task.save(update_fields=['kind', 'updated_at'])
            context.bind(chat=chat)
            return StepResult.go(said or 'This is a question about us.')

        agents = targets.resolve_all(data.get('ids') or [data.get('id')])
        if not agents:
            return StepResult.blocked(said or NOWHERE_TO_PUT_IT)

        self._assign(context, chat, agents, said, outcome,
                     notes=str(data.get('notes') or '').strip())
        return StepResult.go(said)

    def _assign(self, context, chat, agents, reasoning, outcome=None, notes=''):
        """Records the assignment, then has the Task Manager say why it landed
        there — in that order, so the message the requester reads is already
        true of the ticket it is about."""
        task = context.task
        TunnelTaskService.assign(task, agents, notes=notes or None)

        manager = PlatformDefaults.task_manager(task.org)
        if outcome is not None and outcome.turns:
            ChatService.add_assistant_message(
                chat, outcome.deliberation, agent=manager,
                kind=MessageKind.THINKING, task=task, payload=outcome.payload)
        ChatService.add_assistant_message(
            chat, reasoning or self._fallback(agents), agent=manager,
            kind=MessageKind.MESSAGE, task=task)

        context.bind(chat=chat, agents=agents)

    def _fallback(self, agents) -> str:
        """Said when the crew placed the work but gave no reason for it. Never
        silence: the requester is owed at least who has it."""
        names = ', '.join(a.name for a in agents)
        return f'This is with {names}.'
