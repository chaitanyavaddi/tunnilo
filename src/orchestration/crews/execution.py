from orchestration.crews.base import AssignedCrew
from provisioning.models import CrewDefinition
from tasks.models import TunnelTask


class TaskExecutionCrew(AssignedCrew):
    """Step C: the same people, doing the work they agreed to do."""

    key = CrewDefinition.Key.EXECUTION

    def __init__(self, task, *, chat=None):
        super().__init__(task, chat=chat)
        # Snapshotted here, not read at brief time: ExecuteStep flips the
        # ticket to in-progress before the run, which erases the very
        # distinction this draws.
        self.delivered = task.status == TunnelTask.Status.NEED_HUMAN

    def facts(self) -> str:
        brief = (self.task.brief or '').strip()
        ask = (
            f'Task Manager brief for you:\n{brief}\n\n'
            if brief else
            f'What they asked: {self.task.raw_text or self.task.title}\n\n'
        )
        return (
            f'{self._standing()}{self.facts_coordination()}\n\n'
            f'Request: {self.task.title}\n'
            f'{ask}'
            f'The conversation so far:\n'
            f'{self.transcript() or "(nothing yet)"}'
        )

    def _standing(self) -> str:
        """Whether there is work to do or a reply to answer.

        The crew is re-entered on every human turn, and without this it read
        every one of them as "go and do the job", so a requester saying thank
        you got the whole answer again. need-human is set the moment the work
        is delivered, which makes it the honest signal that what is waiting is
        a person, not a task.
        """
        if self.delivered:
            return ('You have already delivered this work and the requester has '
                    'replied. Answer what they actually said. Do not do the work '
                    'again and do not repeat your last message.')
        return ('This request is yours. Do it with what you have been given. Only '
                'ask the requester something if the work genuinely cannot start '
                'without their answer.')

    def author(self, outcome):
        """Whoever actually did the work, not whoever chaired it.

        The chair assembles the final answer, so crediting it makes a group of
        specialists sound like one coordinator — the last specialist to speak
        is the one who produced what is being handed over. Matched on role
        first because that is the name CrewAI reports steps under.
        """
        spec = self.spec()
        chair = spec.manager_agent
        for turn in reversed(outcome.turns):
            spoke = (turn.get('speaker') or '').strip().lower()
            for agent in spec.agents:
                if chair is not None and agent.pk == chair.pk:
                    continue
                if spoke in {(agent.role or '').lower(), (agent.name or '').lower()}:
                    return agent
        return spec.agents[0] if spec.agents else chair
