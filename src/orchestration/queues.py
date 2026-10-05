from core.queues import BACKGROUND, INTERACTIVE
from tasks.models import TunnelTask


def queue_for_task(task_id):
    """Routine-born tickets go to the background queue, everything a person
    is waiting on to the interactive one. One cheap indexed lookup at enqueue."""
    born_of_routine = TunnelTask.objects.filter(
        pk=task_id, routine_run__isnull=False).exists()
    return BACKGROUND if born_of_routine else INTERACTIVE
