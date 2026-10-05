"""What every platform crew has in common.

A crew here is three things said together: who is in it, what it is being
asked, and the shape its answer must take. CrewAI calls those Agent, Task and
Crew; this package never says any of those words — the engine owns that
translation, and a crew describes itself as a `CrewSpec` plus a brief.

Subclasses answer two questions and inherit the rest: `roster()` and `facts()`.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace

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

    def __init__(self, task, *, chat=None):
        self.task = task
        self.chat = chat or task.chat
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

        One specialist still gets a chair here — routing relies on it. A crew
        working an assigned ticket does not (see `AssignedCrew.spec`).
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
        # Pending bubble face: a specialist when the ticket has one, else the
        # chair. Task Manager still chairs hierarchical runs; it should not be
        # the only face the requester sees while work is happening.
        roster = [a for a in self.roster() if a is not None]
        lead = roster[0] if roster else self.chair()
        return CrewRun(self.task.org, task=self.task, chat=self.chat,
                       actor=self.task.requester, lead_agent=lead).execute(
            spec, brief.description, brief.expected_output)

    def _spec(self, agents, process, manager) -> CrewSpec:
        return CrewSpec(
            name=self.definition.name,
            agents=tuple(agents),
            process=process,
            manager_agent=manager,
        )


class AssignedCrew(TunnelCrew):
    """A crew that is whoever is on the ticket.

    One agent or six, it is the same shape: the agents on the task, chaired by
    the manager. That used to be two shapes — a single `task.agent`, or an
    AgentGroup with its own goal and its own instructions — and the second one
    is what DECISIONS section 4 removed. A roster that lives on the task
    cannot silently change what some other task does.
    """

    def roster(self) -> list:
        return self.task.assigned_agents

    def facts_coordination(self) -> str:
        """The requester's own instructions for splitting this work.

        Only meaningful with more than one agent, and only ever about this
        task — which is the whole difference from a group's instructions,
        which applied to every task the group ever touched.
        """
        notes = (self.task.coordination_notes or '').strip()
        if not notes or len(self.roster()) < 2:
            return ''
        return ('\n\nHow the requester wants this split between you:\n'
                f'{notes}')

    def spec(self) -> CrewSpec:
        if not self.roster():
            # Nobody is on this ticket at all. A chair on its own is not a
            # crew — it would answer in place of whoever should have been
            # assigned, and hide the fact that nobody was.
            return CrewSpec()
        members = [a for a in self.roster() if a is not None]
        if len(members) == 1:
            # A chair over a single specialist only adds a delegation hop and
            # a rewrite of the answer — two or three extra model calls on
            # every reply. The specialist answers for itself.
            return self._spec(members, SEQUENTIAL, None)
        return super().spec()
