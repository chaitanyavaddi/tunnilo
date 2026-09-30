import re

from chats.models import ChatRun
from chats.services import ChatService, ChatRunService
from core.conversation import MessageKind, MessageRole
from flows.commands import FlowContext, FlowStep, StepResult
from orchestration.crews import TaskExecutionCrew
from provisioning.defaults import PlatformDefaults
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService


class ExecuteStep(FlowStep):
    """Step C — do the work.

    Runs as soon as the request has an owner. There is no gate in front of it
    any more: an agent that genuinely cannot start without an answer asks for
    one in its reply, which is a conversation, where interrogating a requester
    about work the agent already knows how to do was a process.

    The outcome is posted into the conversation by whoever did it; closing the
    ticket is settled against the requester's own confirmation rather than
    against the crew finishing.

    Deliberation lives on the ChatRun explore rail (streamed into the task
    pane the same way test chat shows Exploring), not as a second THINKING
    bubble from the Task Manager.
    """

    name = 'execution'

    def applies_to(self, context: FlowContext) -> bool:
        # Settled is checked here and not only at the worker's door: a
        # finished ticket advanced by anything else would have the work done
        # over the top of it and land back on need-human, which is a closed
        # request quietly reopening itself.
        task = context.task
        if task.status in TunnelTask.SETTLED:
            return False
        # need-human means we already handed the work back. Re-entering here
        # only makes sense when the requester said something new — otherwise
        # a duplicate advance (FlowClaim pending, stale queue) tells the crew
        # "answer what they replied" when they never did, and the chat fills
        # with confused apologies.
        if task.status == TunnelTask.Status.NEED_HUMAN:
            return self._requester_said_something_new(context)
        return True

    @staticmethod
    def _requester_said_something_new(context: FlowContext) -> bool:
        chat = context.chat or context.task.chat
        if chat is None:
            return False
        last_user = (chat.messages
                     .filter(role=MessageRole.USER)
                     .exclude(kind=MessageKind.THINKING)
                     .order_by('-pk')
                     .values_list('pk', flat=True)
                     .first())
        if last_user is None:
            return False
        last_assistant = (chat.messages
                          .filter(role=MessageRole.ASSISTANT)
                          .exclude(kind=MessageKind.THINKING)
                          .order_by('-pk')
                          .values_list('pk', flat=True)
                          .first())
        if last_assistant is None:
            return True
        return last_user > last_assistant

    def run(self, context: FlowContext) -> StepResult:
        task = context.task
        chat = context.chat or task.chat
        if chat is None:
            return StepResult.blocked('This request has no conversation attached, so there is nowhere to work in.')

        crew = TaskExecutionCrew(task, chat=chat)
        spec = crew.spec()
        if not spec.is_runnable:
            return StepResult.blocked("Nobody published is assigned to this yet. Publish the agent on its own page, then reply here.")

        TunnelTaskService.update_status(task, TunnelTask.Status.IN_PROGRESS)
        outcome = crew.kickoff()

        if not outcome:
            TunnelTaskService.update_status(task, TunnelTask.Status.FAILED)
            if outcome is not None and outcome.run is not None:
                ChatRunService.finish_run(
                    outcome.run, ChatRun.Status.FAILED,
                    error=outcome.error or 'No result')
            return StepResult.blocked('The agents ran but produced no result.')

        author = crew.author(outcome) or spec.manager_agent or (
            spec.agents[0] if spec.agents else None)
        message = ChatService.add_assistant_message(
            chat, outcome.reply, agent=author, task=task)

        if outcome.run is not None:
            ChatRunService.finish_run(
                outcome.run, ChatRun.Status.SUCCEEDED, reply_message=message)

        self._settle(task)
        return StepResult.go(outcome.reply)

    def _settle(self, task):
        """Hands the ticket back to the requester, unless the crew already
        finished with it.

        Re-read first, because an agent can close the ticket mid-run with its
        own tool and this instance was loaded before that happened. Writing
        need-human over the top used to undo it: the requester asked to close
        the task, an agent closed it, and the board showed it open anyway.
        """
        task.refresh_from_db(fields=['status'])
        if task.status not in TunnelTask.SETTLED:
            TunnelTaskService.update_status(task, TunnelTask.Status.NEED_HUMAN)


class ClosureRequest:
    """Whether the last thing a person said was "close it".

    A heuristic, and deliberately a narrow one. It exists because the polite
    version does not work: an agent holding the closing tool was asked to
    close a ticket, replied "The task is closed." and never called it. Told
    not to claim a tool result it had not produced, it claimed one anyway.

    So an explicit instruction is honoured by the platform rather than by a
    model's good intentions. Anything softer than these phrases still goes to
    the crew, which has the tool and may use it.
    """

    ASKS = re.compile(
        r'\b(?:'
        r'close (?:the |this |it ?|out )?(?:task|ticket|request|thread)?'
        r'|mark (?:it |this |the task )?(?:as )?(?:done|closed|resolved|complete)'
        r'|(?:task|ticket|this) (?:is |can be )?(?:done|closed|resolved)'
        r')\b', re.IGNORECASE)

    # "do not close it yet", "close it once the tests pass" — an instruction
    # about closing later is not an instruction to close now.
    LATER = re.compile(r"\b(?:do ?n[o']?t|dont|never|not|yet|once|after|until|before)\b",
                       re.IGNORECASE)

    @staticmethod
    def asked_in(chat) -> bool:
        said = ClosureRequest._latest_human_turn(chat)
        if not said:
            return False
        return bool(ClosureRequest.ASKS.search(said)) and not ClosureRequest.LATER.search(said)

    @staticmethod
    def _latest_human_turn(chat) -> str:
        message = (chat.messages
                   .filter(role=MessageRole.USER)
                   .exclude(kind=MessageKind.THINKING)
                   .order_by('-created_at', '-pk')
                   .first())
        return message.content if message else ''


class ClosureStep(FlowStep):
    """Ends the request when the person who opened it says to.

    Before the crew, not after: "close the task" is not a brief, and running
    a whole kickoff to answer it is both slow and how a thread that should
    have ended gets one more paragraph in it.

    Finishing the work and agreeing it is finished stay different facts — the
    crew can be done while the requester still wants a change — so this fires
    on what the requester said and nothing else.
    """

    name = 'closure'

    def applies_to(self, context: FlowContext) -> bool:
        task = context.task
        if task.status in TunnelTask.SETTLED:
            return False
        chat = context.chat or task.chat
        return chat is not None and ClosureRequest.asked_in(chat)

    def run(self, context: FlowContext) -> StepResult:
        task = context.task
        chat = context.chat or task.chat
        TunnelTaskService.close(task)
        ChatService.add_assistant_message(
            chat, f'Closed {task.ref}. Reply here if you need it reopened.',
            agent=task.lead_agent or PlatformDefaults.task_manager(task.org), task=task)
        return StepResult.stop('Closed at the requester\'s word.')
