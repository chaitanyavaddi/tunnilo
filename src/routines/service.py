"""Routine writes, split by concern so the flow editor stays readable."""
from django.db.models import Max
from django.utils.text import slugify

from core.naming import AutoName
from routines.events import RoutineEvents
from routines.models import Routine, RoutineStep, RoutineStepAgent
from routines.schemas import StepUpdateData, TriggerUpdateData
from tasks.schedule import CronExpression, ScheduleKind


class RoutineService:

    @staticmethod
    def visible_to(org, team=None):
        qs = (Routine.objects.filter(org=org)
              .prefetch_related('steps__agent', 'steps__step_agents__agent'))
        return qs.filter(team=team) if team is not None else qs

    @staticmethod
    def get(org, public_id):
        return (Routine.objects.filter(org=org, public_id=public_id)
                .prefetch_related(
                    'steps__agent', 'steps__step_agents__agent', 'runs')
                .first())

    @staticmethod
    def create(org, team, user, name, description='', goal='', agents=None):
        """A new draft routine, paused until its owner sets a trigger."""
        slug = AutoName.unique_slug(
            slugify(name) or 'routine',
            Routine.objects.filter(org=org).values_list('slug', flat=True))
        routine = Routine.objects.create(
            org=org, team=team, owner=user, created_by=user,
            name=name, slug=slug, description=description, goal=goal,
            status=Routine.Status.PAUSED,
        )
        for i, agent in enumerate(agents or []):
            step = RoutineStep.objects.create(
                routine=routine, order=i, kind=RoutineStep.Kind.WORK,
                title=name, agent=agent)
            RoutineStepAgent.objects.create(step=step, agent=agent, order=0)
        return routine

    @staticmethod
    def publish_errors(routine: Routine) -> list[str]:
        """Why Publish would refuse — empty means good to go."""
        errors = []
        has_work = routine.steps.filter(kind=RoutineStep.Kind.WORK).exists()
        if not has_work:
            errors.append('Add at least one Task step before publishing.')
        if routine.uses_schedule and not routine.cron_expression:
            errors.append('Set a schedule time before publishing.')
        if (routine.trigger_kind == Routine.TriggerKind.SLACK
                and not routine.post_channel_id):
            errors.append('Pick a Slack channel for on-demand runs.')
        if (not routine.uses_schedule and not routine.uses_slack):
            errors.append('Configure a trigger before publishing.')
        return errors

    @staticmethod
    def publish(routine: Routine, actor=None) -> Routine:
        errors = RoutineService.publish_errors(routine)
        if errors:
            raise ValueError(errors[0])
        routine.status = Routine.Status.ACTIVE
        routine.save(update_fields=['status', 'updated_at'])
        RoutineEvents.published(routine, actor=actor)
        RoutineEvents.scheduled(routine, actor=actor)
        return routine

    @staticmethod
    def pause(routine: Routine, actor=None) -> Routine:
        routine.status = Routine.Status.PAUSED
        routine.save(update_fields=['status', 'updated_at'])
        RoutineEvents.paused(routine, actor=actor)
        RoutineEvents.scheduled(routine, actor=actor)
        return routine

    @staticmethod
    def delete(routine: Routine, actor=None) -> None:
        org, pk, name = routine.org, routine.pk, routine.name
        routine.delete()
        RoutineEvents.deleted(org, pk, name=name, actor=actor)


class RoutineStepService:
    """Add, update, remove and reorder steps. Order is always dense from zero."""

    DEFAULT_TITLES = {
        RoutineStep.Kind.WORK: 'Untitled task',
        RoutineStep.Kind.WAIT: 'Wait',
    }

    @classmethod
    def add(cls, routine, kind: str) -> RoutineStep:
        highest = (
            RoutineStep.objects.filter(routine=routine)
            .aggregate(m=Max('order')).get('m')
        )
        next_order = 0 if highest is None else highest + 1
        defaults = {
            'routine': routine,
            'order': next_order,
            'kind': kind,
            'title': cls.DEFAULT_TITLES.get(kind, 'Untitled step'),
        }
        if kind == RoutineStep.Kind.WAIT:
            defaults.update(wait_amount=2, wait_unit=RoutineStep.WaitUnit.HOURS,
                            title='Wait 2 hours')
        return RoutineStep.objects.create(**defaults)

    @staticmethod
    def update(step: RoutineStep, data: StepUpdateData) -> RoutineStep:
        if step.is_work:
            step.title = data.title
            step.instructions = data.instructions
            step.produces = data.produces
            step.coordination_notes = data.coordination_notes
            step.wait_amount = None
            step.wait_unit = RoutineStep.WaitUnit.HOURS
            step.save()
            RoutineStepService.set_agents(step, data.agent_ids)
        elif step.is_wait:
            amount = data.wait_amount or 1
            unit = data.wait_unit or RoutineStep.WaitUnit.HOURS
            unit_label = dict(RoutineStep.WaitUnit.choices).get(unit, unit).lower()
            if amount == 1:
                unit_label = unit_label.rstrip('s')
            step.title = f'Wait {amount} {unit_label}'
            step.wait_amount = amount
            step.wait_unit = unit
            step.instructions = ''
            step.produces = ''
            step.coordination_notes = ''
            step.agent_id = None
            step.save()
            RoutineStepService.set_agents(step, [])
        return step

    @staticmethod
    def set_agents(step: RoutineStep, agent_ids: list[int]) -> None:
        RoutineStepAgent.objects.filter(step=step).delete()
        for i, agent_id in enumerate(agent_ids):
            RoutineStepAgent.objects.create(step=step, agent_id=agent_id, order=i)
        step.agent_id = agent_ids[0] if agent_ids else None
        step.save(update_fields=['agent_id', 'updated_at'])

    @staticmethod
    def delete(step: RoutineStep) -> None:
        routine = step.routine
        step.delete()
        RoutineStepService.resequence(routine)

    @staticmethod
    def move(step: RoutineStep, direction: str) -> None:
        """Swap with the neighbour above or below, then resequence."""
        routine = step.routine
        steps = list(routine.steps.order_by('order', 'pk'))
        try:
            idx = next(i for i, s in enumerate(steps) if s.pk == step.pk)
        except StopIteration:
            return
        swap_with = idx - 1 if direction == 'up' else idx + 1
        if swap_with < 0 or swap_with >= len(steps):
            return
        steps[idx], steps[swap_with] = steps[swap_with], steps[idx]
        for i, s in enumerate(steps):
            if s.order != i:
                s.order = i
                s.save(update_fields=['order', 'updated_at'])

    @staticmethod
    def reorder(routine: Routine, step_ids: list[int]) -> None:
        """Apply an explicit order from drag-and-drop (list of step pks)."""
        by_id = {s.pk: s for s in routine.steps.all()}
        seen = set()
        order = 0
        for pk in step_ids:
            step = by_id.get(pk)
            if step is None or pk in seen:
                continue
            seen.add(pk)
            if step.order != order:
                step.order = order
                step.save(update_fields=['order', 'updated_at'])
            order += 1
        for step in routine.steps.exclude(pk__in=seen).order_by('order', 'pk'):
            if step.order != order:
                step.order = order
                step.save(update_fields=['order', 'updated_at'])
            order += 1

    @staticmethod
    def resequence(routine: Routine) -> None:
        for i, step in enumerate(routine.steps.order_by('order', 'pk')):
            if step.order != i:
                step.order = i
                step.save(update_fields=['order', 'updated_at'])


class RoutineTriggerService:
    """Schedule, Slack, or both — the one card at the top of the flow."""

    @staticmethod
    def update(routine: Routine, data: TriggerUpdateData) -> Routine:
        routine.trigger_kind = data.trigger_kind
        routine.post_channel_id = data.post_channel_id
        routine.post_channel_name = data.post_channel_name
        routine.slack_match = data.slack_match
        routine.schedule_timezone = data.schedule_timezone

        if data.trigger_kind in (Routine.TriggerKind.SCHEDULE, Routine.TriggerKind.BOTH):
            days = data.schedule_weekdays
            kind = data.schedule_kind
            routine.schedule_kind = kind
            routine.schedule_time = data.schedule_time
            routine.schedule_weekdays = ','.join(str(d) for d in days)
            routine.schedule_weekday = days[0] if days else None
            routine.schedule_day_of_month = None
            routine.cron_expression = CronExpression.from_schedule(
                kind, data.schedule_time, routine.schedule_weekday,
                None, '', weekdays=days,
            ).value
        else:
            routine.schedule_kind = ScheduleKind.NONE
            routine.schedule_time = None
            routine.schedule_weekday = None
            routine.schedule_weekdays = ''
            routine.schedule_day_of_month = None
            routine.cron_expression = ''
            routine.next_run_at = None

        routine.save()
        RoutineEvents.scheduled(routine)
        return routine
