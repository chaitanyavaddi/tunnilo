"""What every platform crew has in common.

A crew here is three things said together: who is in it, what it is being
asked, and the shape its answer must take. CrewAI calls those Agent, Task and
Crew; this package never says any of those words — the engine owns that
translation, and a crew describes itself as a `CrewSpec` plus a brief.

Subclasses answer two questions and inherit the rest: `roster()` and `facts()`.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace

from agents.groups import AgentGroupService
from chats.services import ChatService, TurnToolRegistry
from engine.commands import CrewSpec
from engine.frames import HIERARCHICAL, SEQUENTIAL
from flows.commands import CrewRun
from provisioning.defaults import PlatformDefaults


@dataclass(frozen=True)
class Brief:
    """What a crew is asked, and what its answer has to look like.

    Assembled at run time from the org's own CrewDefinition plus the facts of
    this request, so retuning a crew is an edit to a row rather than a deploy.
    """
    description: str
    expected_output: str


class TunnelCrew(ABC):
    """One named crew, assembled for one request."""

    key = ''

    def __init__(self, task, *, chat=None, group=None):
        self.task = task
        self.chat = chat or task.chat
        self.group = group
        self.definition = PlatformDefaults.crew(task.org, self.key)
        self.manager = PlatformDefaults.task_manager(task.org)

    # ── What a subclass provides ─────────────────────────────────────

    @abstractmethod
    def roster(self) -> list:
        """The agents this crew is made of, chair excluded."""

    @abstractmethod
    def facts(self) -> str:
        """Everything about this request the crew needs in front of it."""

    # ── What every crew gets ─────────────────────────────────────────

    def chair(self):
        """Who runs the meeting — the org's task manager, unless a subclass
        says otherwise."""
        return self.manager

    def spec(self) -> CrewSpec:
        """The crew as something the engine can run.

        A chair is only named on a hierarchical process and never sits in the
        roster it chairs: CrewAI refuses a crew that gets either half wrong.

        One specialist still gets a chair. The chair is the point: it is what
        makes a manager ask the person who would do the work what they need,
        rather than answering for them.
        """
        chair = self.chair()
        members = [a for a in self.roster() if a is not None]
        if chair is not None:
            members = [a for a in members if a.pk != chair.pk]

        if chair is not None and members:
            return self._spec(members, HIERARCHICAL, chair)
        if members:
            return self._spec(members, SEQUENTIAL, None)
        if chair is not None:
            return self._spec([chair], SEQUENTIAL, None)
        return CrewSpec()

    def brief(self) -> Brief:
        return Brief(
            description=f'{self.facts()}\n\n{self.definition.instruction}\n\n'
                        f'{self.definition.expected_output}',
            expected_output=self.definition.expected_output,
        )

    def members(self) -> list:
        """Everyone at the table, chair first — who a decision may name."""
        spec = self.spec()
        return [a for a in (spec.manager_agent, *spec.agents) if a is not None]

    def transcript(self) -> str:
        """The conversation so far, as the crew reads it."""
        if self.chat is None:
            return ''
        return '\n'.join(
            f'{m.speaker}: {m.content}'
            for m in ChatService.messages(self.chat, include_thinking=False)
        )

    def tools(self) -> list:
        """What this crew can do to the ticket it is talking about.

        The registry is asked with no agent, which is what selects the
        ticket-scoped tools and leaves out the ones that belong to a named
        manager. Every agent in the run gets them: an agent that has just been
        told "close the task" needs to be able to close the task, whichever
        one of them the requester happened to be talking to.
        """
        if self.chat is None:
            return []
        return TurnToolRegistry.build(self.chat, None)

    def kickoff(self):
        """Runs it. Every `engine:*` event for this crew comes out of here."""
        brief = self.brief()
        spec = replace(self.spec(), extra_tools=tuple(self.tools()))
        return CrewRun(self.task.org, task=self.task, chat=self.chat,
                       group=self.group, actor=self.task.requester).execute(
            spec, brief.description, brief.expected_output)

    def _spec(self, agents, process, manager) -> CrewSpec:
        return CrewSpec(
            name=self.definition.name,
            agents=tuple(agents),
            process=process,
            manager_agent=manager,
        )


class GroupCrew(TunnelCrew):
    """A crew that *is* an agent group.

    With no group the ticket's single assigned agent is the whole roster, and
    the base spec is exactly right.
    """

    def roster(self) -> list:
        if self.group is not None:
            return list(AgentGroupService.spec(self.group).agents)
        return [self.task.agent] if self.task.agent is not None else []

    def spec(self) -> CrewSpec:
        if self.group is not None:
            return AgentGroupService.spec(self.group, chair=self.chair())
        if self.task.agent is None:
            # Nobody is on this ticket at all. A chair on its own is not a
            # crew — it would answer in place of whoever should have been
            # assigned, and hide the fact that nobody was.
            return CrewSpec()
        return super().spec()
