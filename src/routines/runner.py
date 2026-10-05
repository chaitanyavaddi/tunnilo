"""Turn a Routine into a RoutineRun and walk its ordered steps."""
from datetime import timedelta

from django.utils import timezone
from django_q.models import Schedule
from django_q.tasks import schedule

from core.conversation import Origin
from routines.models import Routine, RoutineRun, RoutineStep
from tasks.artifacts import ArtifactStore
from tasks.models import TunnelTask
from tasks.service import TunnelTaskService


SUMMARY_LIMIT = 2000


class RoutineRunner:
    """Start a run and advance Work / Wait steps in order."""

    @staticmethod
    def start(routine: Routine, *, actor=None) -> RoutineRun:
        run = RoutineRun.objects.create(
            routine=routine,
            status=RoutineRun.Status.RUNNING,
            started_by=actor,
        )
        RoutineRunner.advance(run)
        return run

    @staticmethod
    def advance(run: RoutineRun) -> None:
        """Execute the next pending step, or finish the run."""
        run.refresh_from_db()
        if run.status != RoutineRun.Status.RUNNING:
            return

        steps = list(run.routine.steps.order_by('order', 'pk'))
        if not steps:
            RoutineRunner.finish(run, RoutineRun.Status.SUCCESS)
            return

        cursor = run.current_step
        if cursor is None:
            step = steps[0]
        else:
            try:
                idx = next(i for i, s in enumerate(steps) if s.pk == cursor.pk)
            except StopIteration:
                RoutineRunner.finish(run, RoutineRun.Status.SUCCESS)
                return
            if idx + 1 >= len(steps):
                RoutineRunner.finish(run, RoutineRun.Status.SUCCESS)
                return
            step = steps[idx + 1]

        run.current_step = step
        run.save(update_fields=['current_step', 'updated_at'])

        if step.is_wait:
            RoutineRunner._schedule_wait(run, step)
            return

        RoutineRunner._start_work_step(run, step)

    @staticmethod
    def on_task_settled(task: TunnelTask) -> None:
        """Called when a routine-born Work task reaches success or failed."""
        if task.routine_run_id is None:
            return
        run = task.routine_run
        if run is None or run.status != RoutineRun.Status.RUNNING:
            return
        if task.status == TunnelTask.Status.FAILED:
            RoutineRunner.finish(run, RoutineRun.Status.FAILED)
            return
        if run.current_step_id and task.routine_step_id != run.current_step_id:
            return
        RoutineRunner.advance(run)

    @staticmethod
    def finish(run: RoutineRun, status: str) -> None:
        run.status = status
        run.finished_at = timezone.now()
        run.save(update_fields=['status', 'finished_at', 'updated_at'])

    @staticmethod
    def _start_work_step(run: RoutineRun, step: RoutineStep) -> TunnelTask:
        prior = RoutineRunner._prior_handoff(run, step)
        body_parts = []
        if step.instructions:
            body_parts.append(step.instructions.strip())
        if prior:
            body_parts.append(prior)
        if run.routine.goal:
            body_parts.append(f'Routine goal: {run.routine.goal.strip()}')
        description = '\n\n'.join(body_parts) or step.title

        agents = step.assigned_agents
        actor = run.started_by or run.routine.owner
        task = TunnelTask.objects.create(
            org=run.routine.org,
            team=run.routine.team,
            title=step.title or f'{run.routine.name} · step',
            raw_text=description,
            brief=prior[:SUMMARY_LIMIT] if prior else '',
            requester=actor,
            requester_email=getattr(actor, 'email', '') or '',
            coordination_notes=step.coordination_notes,
            status=TunnelTask.Status.IN_QUEUE,
            origin=Origin.ROUTINE,
            routine_run=run,
            routine_step=step,
            platform_channel_id=run.platform_channel_id,
            source_thread_key=run.thread_key,
        )
        TunnelTaskService._open_conversation(
            task, description, origin=Origin.ROUTINE)
        TunnelTaskService._assign_ref(task)
        if agents:
            TunnelTaskService.assign(task, agents, actor=actor)
        from tasks.events import TaskEvents
        TaskEvents.created(task, actor=actor)
        return task

    @staticmethod
    def _prior_handoff(run: RoutineRun, step: RoutineStep) -> str:
        """Short summary (+ artifact URI when present) from the previous Work step."""
        earlier = (
            RoutineStep.objects
            .filter(routine_id=step.routine_id, order__lt=step.order, kind=RoutineStep.Kind.WORK)
            .order_by('-order', '-pk')
            .first()
        )
        if earlier is None:
            return ''

        label = earlier.produces or earlier.title
        parts = [f'Previous step handed over: {label}']

        prior_task = (
            TunnelTask.objects
            .filter(routine_run=run, routine_step=earlier)
            .order_by('-pk')
            .first()
        )
        if prior_task is None:
            return '\n'.join(parts)

        artifact = prior_task.artifacts.filter(kind='outcome').order_by('-pk').first()
        if artifact is not None:
            if artifact.summary:
                parts.append(artifact.summary[:SUMMARY_LIMIT])
            link = ArtifactStore.link(artifact)
            if link:
                parts.append(f'Full outcome: {link}')
            return '\n'.join(parts)

        text = (prior_task.brief or prior_task.raw_text or '').strip()
        if text:
            parts.append(text[:SUMMARY_LIMIT])
        return '\n'.join(parts)

    @staticmethod
    def _schedule_wait(run: RoutineRun, step: RoutineStep) -> None:
        amount = step.wait_amount or 1
        unit = step.wait_unit or RoutineStep.WaitUnit.HOURS
        delta = (
            timedelta(days=amount)
            if unit == RoutineStep.WaitUnit.DAYS
            else timedelta(hours=amount)
        )
        when = timezone.now() + delta
        name = f'routine-wait:{run.pk}:{step.pk}'
        Schedule.objects.filter(name=name).delete()
        schedule(
            'routines.tasks.resume_routine_run',
            run_id=run.pk,
            schedule_type=Schedule.ONCE,
            next_run=when,
            name=name,
            repeats=1,
        )
