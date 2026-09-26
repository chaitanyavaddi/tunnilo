"""Tools bound to one specific ticket, handed to whichever agent is answering
in its conversation.

Not tools.Tool rows: engine.crewai_tools only executes kind=builtin rows off
its catalogue, so a hand-written tool like this attaches through
build_agent's extra_tools instead — see chats.services.turn_tools.
"""
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from tasks.models import TunnelTask
from tasks.service import TunnelTaskService


class CloseTaskInput(BaseModel):
    resolution_summary: str = Field(
        ..., description="One sentence: what was done, for the task's own history."
    )


class CloseTaskTool(BaseTool):
    name: str = 'Close this task'
    description: str = (
        'Mark this task resolved. Only call this after the requester has '
        'explicitly said the work is done and they are happy to close it — '
        'ask first ("does this look resolved — should I close it?"), never '
        'call this on your own judgement alone or before they answer.'
    )
    args_schema: Type[BaseModel] = CloseTaskInput
    task_id: int

    def _run(self, resolution_summary: str) -> str:
        task = TunnelTask.objects.filter(pk=self.task_id).first()
        if task is None:
            return 'Task no longer exists.'
        TunnelTaskService.close(task)
        return f'Closed. {resolution_summary}'


class ReopenTaskInput(BaseModel):
    reason: str = Field(..., description='One sentence: why this task is being reopened.')


class ReopenTaskTool(BaseTool):
    name: str = 'Reopen this task'
    description: str = (
        'Reopen this task — only meaningful if it was already closed. Sets '
        'it back to in progress. Only call this if the requester actually '
        'asks you to reopen it or says the work needs to continue.'
    )
    args_schema: Type[BaseModel] = ReopenTaskInput
    task_id: int

    def _run(self, reason: str) -> str:
        task = TunnelTask.objects.filter(pk=self.task_id).first()
        if task is None:
            return 'Task no longer exists.'
        TunnelTaskService.reopen(task)
        return f'Reopened. {reason}'

