from chats.services import ChatService
from core.conversation import MessageKind
from flows.commands import FlowContext, FlowStep, StepResult
from orchestration.crews import AgentIntroduction, OrgDirectory, TaskIntroductionCrew
from provisioning.defaults import PlatformDefaults
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService


class IntroductionStep(FlowStep):
    """Answers a question about the place, rather than planning it as work.

    "What can you do?" has nothing to plan and nothing to execute — the answer
    *is* the whole job. Put through the ordinary journey it would be routed to
    whichever agent read closest, asked a clarifying question it has no answer
    to, and left on a board as if somebody owed somebody something.

    Routing decides this belongs here (see RoutingStep) and sends the ticket to
    the org's introduction group; this step recognises that group and takes
    over. It stops the flow rather than advancing it, so the working step
    never runs.

    The ticket lands on need-human rather than closing, because a question
    invites another one: the next reply re-enters here and gets answered too,
    which is what a conversation is.
    """

    name = 'introduction'

    def applies_to(self, context: FlowContext) -> bool:
        return (context.task.status not in TunnelTask.SETTLED
                and PlatformDefaults.is_introduction_group(context.group or context.task.group))

    def run(self, context: FlowContext) -> StepResult:
        task = context.task
        chat = context.chat or task.chat
        if chat is None:
            return StepResult.blocked('There is nowhere to answer this.')

        crew = TaskIntroductionCrew(task, chat=chat, group=task.group)
        if not crew.spec().is_runnable:
            return StepResult.blocked(
                'There are no teams here to introduce yet. Create one, then ask again.')

        outcome = crew.kickoff()
        if not outcome:
            return StepResult.blocked('I could not put an answer together for that.')

        chief = crew.chair()
        if outcome.turns:
            ChatService.add_assistant_message(
                chat, outcome.deliberation, agent=chief,
                kind=MessageKind.THINKING, task=task, payload=outcome.payload)
        ChatService.add_assistant_message(chat, outcome.reply, agent=chief, task=task)
        self._roll_call(chat, task)
        TunnelTaskService.update_status(task, TunnelTask.Status.NEED_HUMAN)
        return StepResult.stop('Answered.')

    def _roll_call(self, chat, task):
        """Every agent says who it is, in its own name.

        Not the chief reciting a roster. An introduction posted by the person
        being introduced carries their face and their name in the thread,
        which is the whole difference between meeting somebody and being told
        about them — and it is what was asked for.

        Once per conversation. A follow-up question gets the chief's answer
        and not the whole room standing up again.
        """
        if self._already_introduced(chat):
            return
        for _team, agents in OrgDirectory(task.org).agents_by_team():
            for agent in agents:
                ChatService.add_assistant_message(
                    chat, AgentIntroduction.of(agent), agent=agent, task=task)

    def _already_introduced(self, chat) -> bool:
        return chat.messages.filter(agent__is_internal=False).exists()
