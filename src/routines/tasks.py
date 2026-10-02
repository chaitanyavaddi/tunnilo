"""django-q entrypoints for routines — keep thin; logic lives in the runner."""


def run_scheduled_routine(routine_id: int):
    """Cron fire: start a new run if the routine is still active."""
    from routines.models import Routine
    from routines.runner import RoutineRunner

    routine = Routine.objects.filter(pk=routine_id).first()
    if routine is None or not routine.is_active:
        return None
    return RoutineRunner.start(routine, actor=routine.owner)


def start_routine_run(routine_id: int, actor_id: int | None = None):
    """Run now (or any explicit start) — does not require Active."""
    from django.contrib.auth import get_user_model
    from routines.models import Routine
    from routines.runner import RoutineRunner

    routine = Routine.objects.filter(pk=routine_id).first()
    if routine is None:
        return None
    actor = None
    if actor_id:
        actor = get_user_model().objects.filter(pk=actor_id).first()
    return RoutineRunner.start(routine, actor=actor or routine.owner)


def resume_routine_run(run_id: int):
    """After a Wait step's delay — continue the chain."""
    from routines.models import RoutineRun
    from routines.runner import RoutineRunner

    run = RoutineRun.objects.filter(pk=run_id).first()
    if run is None or run.status != RoutineRun.Status.RUNNING:
        return None
    RoutineRunner.advance(run)
    return run
