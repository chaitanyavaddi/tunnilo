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
    """

    key = CrewDefinition.Key.ROUTING

    def __init__(self, task, *, chat=None, group=None):
        super().__init__(task, chat=chat, group=group)
        self.rosters = Rosters.assemble(
            task.org, PlatformDefaults.teams_for(task.org, task.requester), task.requester)
        # Offered alongside the teams rather than as a special answer of its
        # own. Its goal says it introduces the place, so a question about the
        # place matches it the way any request matches any roster — one fewer
        # branch in the decision, and one fewer thing for a brief to know.
        self.introductions = PlatformDefaults.introduction_group(task.org)

    def roster(self) -> list:
        return [PlatformDefaults.team_manager(roster.team) for roster in self.rosters.teams]

    def targets(self):
        targets = self.rosters.targets()
        if self.introductions is not None:
            targets.add_groups([self.introductions])
        return targets

    def facts(self) -> str:
        blocks = [
            'A new request came in and needs an owner.\n\n'
            f'Title: {self.task.title}\n'
            f'What they asked: {self.task.raw_text or self.task.title}\n\n'
            f'Who is available, by team:\n\n{self.rosters.as_text()}',
        ]
        if self.introductions is not None:
            blocks.append(
                '### Always available, whatever team you are on\n'
                f'- id={self.introductions.pk}: {self.introductions.handle} — '
                f'{self.introductions.goal}')
        return '\n\n'.join(blocks)
