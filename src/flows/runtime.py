"""The lifecycle itself: a context, a step, and the runner that walks them.

Deliberately not `crewai.flow.Flow`. A CrewAI Flow is one run, in one process,
kicked off once and carried to completion; this one is re-entrant. It moves a
ticket by exactly as much as it can move right now and returns, and it is
entered again on every human reply — possibly days later, possibly on another
worker. The state it works on is the domain's own (status, agent, group, chat),
not an opaque per-run blob.
"""
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class FlowContext:
    """What one pass through the flow is working on.

    Threaded through every step rather than re-queried, so a step can see what
    the one before it decided without either of them reaching into the
    database for state the other already has.
    """
    task: object
    actor: object = None
    chat: object = None
    # Who routing put on this pass, so a later step does not re-read the
    # database for a decision the step before it just made.
    agents: list = field(default_factory=list)
    notes: dict = field(default_factory=dict)
    # Set when the flow gave up rather than finished — see StepResult.blocked.
    blocked_by: str = ''

    def bind(self, **kwargs) -> 'FlowContext':
        for key, value in kwargs.items():
            setattr(self, key, value)
        return self


@dataclass(frozen=True)
class StepResult:
    """Whether the flow should keep going, and why not if it shouldn't.

    `stop` and `blocked` are different endings. Stopping is normal — the
    agent answered and is waiting on the requester. Being blocked means nobody
    can proceed at all, and a request that quietly sits there forever is worse
    than one that fails: the person who asked has no way to tell the
    difference between thinking and broken.
    """
    advanced: bool = True
    output: str = ''
    reason: str = ''
    is_blocked: bool = False

    @classmethod
    def go(cls, output='') -> 'StepResult':
        return cls(advanced=True, output=output)

    @classmethod
    def stop(cls, reason='') -> 'StepResult':
        return cls(advanced=False, reason=reason)

    @classmethod
    def blocked(cls, reason='') -> 'StepResult':
        return cls(advanced=False, reason=reason, is_blocked=True)


class FlowStep(ABC):
    """One move in a task's journey.

    Steps are classes, not functions, so a deployment can substitute one
    (a different routing strategy, a stricter planner) without touching the
    runner or any other step.
    """

    name = 'step'

    @abstractmethod
    def run(self, context: FlowContext) -> StepResult:
        ...

    def applies_to(self, context: FlowContext) -> bool:
        return True


class TaskFlow:
    """The platform's default journey for a request.

    Intake → routing → execution, re-entered on every human reply. The
    sequence is data, not control flow, so a step can be inserted or replaced
    without rewriting the runner.
    """

    def __init__(self, steps):
        self._steps = list(steps)

    def run(self, context: FlowContext) -> FlowContext:
        for step in self._steps:
            if not step.applies_to(context):
                continue
            try:
                result = step.run(context)
            except Exception:
                logger.exception('Flow step %s failed for task %s',
                                 step.name, getattr(context.task, 'ref', '?'))
                return context
            if not result.advanced:
                context.notes[step.name] = result.reason
                context.blocked_by = result.reason if result.is_blocked else ''
                return context
            context.notes[step.name] = result.output
        return context
