from chats.services import ChatService
from flows.commands import FlowContext, TaskFlow
from orchestration.briefing import BriefingStep
from orchestration.execution import ClosureStep, ExecuteStep
from orchestration.introduction import IntroductionStep
from orchestration.routing import RoutingStep
from provisioning.defaults import PlatformDefaults
from tasks.events import TaskEvents
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService

# The platform default, in the order the journey actually happens. Routing
# runs once — it bows out as soon as the request has an owner — and writes
# the Task Manager brief. Briefing fills that handoff when the requester
# already picked agents themselves. The working step runs on every turn after.
#
# Introduction sits between routing and work rather than beside them: a
# question about this place has nothing to do, so it answers and stops.
# Closure sits ahead of both working steps on purpose: "close the task" is
# not a brief, and running a crew to answer it is how a thread that should
# have ended gets one more paragraph in it.
#
# There is no planning step. A request went into a holding phase where a crew
# interrogated the requester about work it already knew how to do, which cost
# a round trip and an apology on nearly every simple ask. An agent that
# genuinely cannot start without an answer asks for one in its reply.
DEFAULT_STEPS = (
    RoutingStep(), BriefingStep(), IntroductionStep(), ClosureStep(), ExecuteStep(),
)


class TaskFlowRunner:
    """Moves a request along by exactly as much as it can move right now.

    Called from the same place every time — a django-q job — whether the
    trigger was the ticket being created or a human replying in its
    conversation. The steps decide for themselves which of them apply, so the
    caller never has to know what state the ticket is in.
    """

    @staticmethod
    def advance(task, actor=None) -> FlowContext:
        context = FlowContext(
            task=task,
            actor=actor or task.requester,
            chat=task.chat,
            agents=task.assigned_agents,
        )
        TaskFlow(DEFAULT_STEPS).run(context)
        if context.blocked_by:
            TaskFlowRunner._report(context)
        return context

    @staticmethod
    def _report(context):
        """Says out loud that the flow cannot proceed.

        A request that stalls in silence is worse than one that fails: from
        the outside, thinking and broken look identical, and the person who
        asked has no way to tell how long to wait. The manager says what is in
        the way, and the ticket moves to need-human so it stops looking busy.
        """
        task, chat = context.task, context.chat or context.task.chat
        if chat is not None:
            ChatService.add_assistant_message(
                chat, context.blocked_by,
                agent=PlatformDefaults.task_manager(task.org), task=task)
        TaskEvents.blocked(task, context.blocked_by)
        TunnelTaskService.update_status(task, TunnelTask.Status.NEED_HUMAN)

    @staticmethod
    def should_advance(task) -> bool:
        """A ticket is waiting on us unless it is finished. Kept here rather
        than in a subscriber so both triggers agree on it."""
        if task is None:
            return False
        return task.status not in TunnelTask.SETTLED
