"""The platform's own crews, one class each.

A step composes a crew rather than assembling one inline, so who is in the
room and what they are asked is a thing you can read, test and substitute —
and so retuning a crew is an edit to `provisioning.CrewDefinition` rather than
a change to the step that runs it.
"""
from orchestration.crews.base import AssignedCrew, Brief, TunnelCrew
from orchestration.crews.directory import AgentIntroduction, OrgDirectory
from orchestration.crews.execution import TaskExecutionCrew
from orchestration.crews.introduction import TaskIntroductionCrew
from orchestration.crews.roster import Rosters, Targets, TeamRoster
from orchestration.crews.routing import TaskRoutingCrew

__all__ = [
    'AgentIntroduction', 'AssignedCrew', 'Brief', 'OrgDirectory', 'Rosters', 'Targets',
    'TaskExecutionCrew', 'TaskIntroductionCrew', 'TaskRoutingCrew', 'TeamRoster',
    'TunnelCrew',
]
