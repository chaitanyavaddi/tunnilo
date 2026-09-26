from orchestration.crews.base import TunnelCrew
from orchestration.crews.roster import Rosters
from provisioning.defaults import PlatformDefaults
from provisioning.models import CrewDefinition


class TaskRoutingCrew(TunnelCrew):
    """Step A: the Task Manager and one Team Manager per team the requester
    sits under, convened to decide who takes the request.

    Formed dynamically — two teams means two Team Manager instances — and each
    of them brings its own team's roster, so intent is judged against what a
    team is actually for rather than against one flat list of everybody.

    This crew used to be a stored AgentGroup row, rebuilt per user on every
    sign-in. It never needed to be: `engine.frames.CrewSpec` takes "these
    agents, this chair" directly, and a row that exists only to be assembled
    and read back once is a row that can go out of date.
    """

    key = CrewDefinition.Key.ROUTING

    def __init__(self, task, *, chat=None):
        super().__init__(task, chat=chat)
        self.rosters = Rosters.assemble(
            task.org, PlatformDefaults.teams_for(task.org, task.requester), task.requester)

    def roster(self) -> list:
        return [PlatformDefaults.team_manager(roster.team) for roster in self.rosters.teams]

    def targets(self):
        return self.rosters.targets()

    def facts(self) -> str:
        return (
            'A new request came in and needs an owner.\n\n'
            f'Title: {self.task.title}\n'
            f'What they asked: {self.task.raw_text or self.task.title}\n\n'
            f'Who is available, by team:\n\n{self.rosters.as_text()}'
        )
