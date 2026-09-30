"""When agents are already on the ticket but nobody wrote them a brief.

User-picked assignees skip RoutingStep, so the Task Manager still needs one
pass to expand the ask into a handoff before the execution crew collaborates.
"""
from chats.services import ChatService, ChatRunService
from chats.models import ChatRun
from core.conversation import MessageKind
from engine.commands import CrewSpec
from engine.frames import SEQUENTIAL
from flows.commands import CrewRun, Decision, FlowContext, FlowStep, StepResult
from orchestration.routing import fallback_brief
from provisioning.defaults import PlatformDefaults
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService


class BriefingStep(FlowStep):
    """Write the Task Manager brief when routing never ran.

    Applies only when the ticket already has owners and an empty brief —
    Automatic routing fills the brief itself. Collaboration (ExecuteStep)
    follows once this handoff exists.
    """

    name = 'briefing'

    EXPECTED = (
        'Reply with ONLY a JSON object, no other text:\n'
        '{"brief": "markdown for the assigned agents: what they want, then a '
        'short numbered plan of who does what"}'
    )

    def applies_to(self, context: FlowContext) -> bool:
        task = context.task
        return (
            task.kind == TunnelTask.Kind.WORK
            and task.is_routed
            and not (task.brief or '').strip()
            and task.status not in TunnelTask.SETTLED
        )

    def run(self, context: FlowContext) -> StepResult:
        task = context.task
        chat = context.chat or task.chat
        if chat is None:
            return StepResult.blocked('This request has no conversation attached.')

        agents = task.assigned_agents
        if not agents:
            return StepResult.blocked('Nobody is assigned to brief.')

        manager = PlatformDefaults.task_manager(task.org)
        outcome = CrewRun(
            task.org, task=task, chat=chat, actor=task.requester,
            lead_agent=manager,
        ).execute(
            CrewSpec(name='Task briefing', agents=(manager,), process=SEQUENTIAL),
            self._ask(task, agents),
            self.EXPECTED,
        )

        data = Decision.parse(outcome.reply) if outcome else {}
        brief = str(data.get('brief') or '').strip()
        if not brief:
            brief = fallback_brief(task, agents, task.coordination_notes or '')

        TunnelTaskService.set_brief(task, brief)
        spoken = (
            f'This is with {", ".join(a.name for a in agents)}.\n\n{brief}'
        )
        message = ChatService.add_assistant_message(
            chat, spoken, agent=manager, kind=MessageKind.MESSAGE, task=task)

        if outcome is not None and outcome.run is not None:
            ChatRunService.finish_run(
                outcome.run, ChatRun.Status.SUCCEEDED, reply_message=message)

        context.bind(chat=chat, agents=agents)
        return StepResult.go('Brief written.')

    def _ask(self, task, agents) -> str:
        names = ', '.join(f'{a.name} ({a.role or a.goal or "agent"})' for a in agents)
        notes = (task.coordination_notes or '').strip()
        return (
            'The requester already picked who should work this ticket. Write '
            'a clear brief those agents will read before they collaborate.\n\n'
            f'Title: {task.title}\n'
            f'What they asked: {task.raw_text or task.title}\n'
            f'Assigned: {names}\n'
            + (f'How they want it split: {notes}\n' if notes else '')
            + '\n'
            'Restate what they want in clear terms, then a short numbered plan. '
            'Do not invent requirements. Do not do the work yourself.\n\n'
            + self.EXPECTED
        )
