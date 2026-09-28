from django.utils.text import slugify

from core.naming import AutoName
from routines.models import Routine, RoutineStep


class RoutineService:

    @staticmethod
    def visible_to(org, team=None):
        qs = Routine.objects.filter(org=org).prefetch_related('steps__agent')
        return qs.filter(team=team) if team is not None else qs

    @staticmethod
    def get(org, slug):
        return (Routine.objects.filter(org=org, slug=slug)
                .prefetch_related('steps__agent', 'runs').first())

    @staticmethod
    def create(org, team, user, name, description='', agents=None):
        """A new draft routine, paused until its owner schedules it.

        `agents` becomes one step per agent, in order — a routine step names
        exactly one agent (Routine model docstring), so several agents arrive
        as several steps rather than one step nobody can attribute.
        """
        slug = AutoName.unique_slug(
            slugify(name) or 'routine',
            Routine.objects.filter(org=org).values_list('slug', flat=True))
        routine = Routine.objects.create(
            org=org, team=team, owner=user, created_by=user,
            name=name, slug=slug, description=description,
            status=Routine.Status.PAUSED,
        )
        for i, agent in enumerate(agents or []):
            RoutineStep.objects.create(routine=routine, order=i, title=name, agent=agent)
        return routine
