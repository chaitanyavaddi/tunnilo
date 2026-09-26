from orchestration.crews.base import TunnelCrew
from orchestration.crews.directory import OrgDirectory
from provisioning.defaults import PlatformDefaults
from provisioning.models import CrewDefinition


class TaskIntroductionCrew(TunnelCrew):
    """Who we are and what we can do, answered by the people it is about.

    The Staff Chief chairs every team manager in the org — every one of them,
    not only the requester's, because "what is here" is a question about the
    whole place. Each manager introduces its own team; the chief writes the
    reply.

    The directory below is what stops that being a guess. A manager asked to
    describe its roster without one invents plausible agents, which is the
    worst possible answer to "what can you do".
    """

    key = CrewDefinition.Key.INTRODUCTION

    def chair(self):
        """The Staff Chief, not the Task Manager. A question about the place
        is not work to be coordinated."""
        return PlatformDefaults.staff_chief(self.task.org)

    def roster(self) -> list:
        return [PlatformDefaults.team_manager(team)
                for team in OrgDirectory(self.task.org).teams()]

    def facts(self) -> str:
        return (
            'Someone asked a general question about this organisation.\n\n'
            f'What they asked: {self.task.raw_text or self.task.title}\n\n'
            f'The conversation so far:\n{self.transcript() or "(nothing yet)"}\n\n'
            f'Who is actually here — read it, do not recite it:\n\n'
            f'{OrgDirectory(self.task.org).as_text()}'
        )

