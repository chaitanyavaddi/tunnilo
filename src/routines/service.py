from routines.models import Routine


class RoutineService:

    @staticmethod
    def visible_to(org, team=None):
        qs = Routine.objects.filter(org=org).prefetch_related('steps__agent')
        return qs.filter(team=team) if team is not None else qs

    @staticmethod
    def get(org, slug):
        return (Routine.objects.filter(org=org, slug=slug)
                .prefetch_related('steps__agent', 'runs').first())
