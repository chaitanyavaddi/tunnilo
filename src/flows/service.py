from django.utils.text import slugify

from flows.models import Pipeline, PipelineStep, PipelineStepTrigger


class PipelineService:
    @staticmethod
    def get_pipelines(org):
        return Pipeline.objects.filter(org=org).select_related('team').order_by('name')

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return Pipeline.objects.filter(org=org, slug=slugify(name)).exists()

    @staticmethod
    def create_pipeline(org, team, user, data):
        return Pipeline.objects.create(
            org=org,
            team=team,
            name=data.name,
            slug=slugify(data.name),
            description=data.description,
            created_by=user,
        )

    @staticmethod
    def update_pipeline(pipeline, data):
        pipeline.name = data.name
        pipeline.description = data.description
        pipeline.save(update_fields=['name', 'description', 'updated_at'])
        return pipeline

    @staticmethod
    def would_create_cycle(step, trigger_step_id) -> bool:
        """BFS over PipelineStepTrigger edges to catch a step ending up
        triggered by its own (transitive) output."""
        if step is not None and step.pk == trigger_step_id:
            return True
        seen = set()
        frontier = [trigger_step_id]
        while frontier:
            current = frontier.pop()
            if current in seen:
                continue
            seen.add(current)
            if step is not None and current == step.pk:
                return True
            frontier.extend(
                PipelineStepTrigger.objects.filter(step_id=current).values_list('trigger_step_id', flat=True)
            )
        return False

    @staticmethod
    def create_step(pipeline, data):
        step = PipelineStep.objects.create(
            pipeline=pipeline,
            name=data.name,
            step_type=data.step_type,
            group_id=data.group_id,
            trigger_combinator=data.trigger_combinator,
            route_value=data.route_value,
            order=pipeline.steps.count(),
        )
        for trigger_id in data.trigger_step_ids:
            if trigger_id != step.pk and PipelineStep.objects.filter(pk=trigger_id, pipeline=pipeline).exists():
                PipelineStepTrigger.objects.create(step=step, trigger_step_id=trigger_id)
        return step

    @staticmethod
    def update_step(step, data):
        step.name               = data.name
        step.step_type          = data.step_type
        step.group_id           = data.group_id
        step.trigger_combinator = data.trigger_combinator
        step.route_value        = data.route_value
        step.save()

        PipelineStepTrigger.objects.filter(step=step).exclude(trigger_step_id__in=data.trigger_step_ids).delete()
        existing = set(PipelineStepTrigger.objects.filter(step=step).values_list('trigger_step_id', flat=True))
        for trigger_id in data.trigger_step_ids:
            if (trigger_id not in existing and trigger_id != step.pk
                    and not PipelineService.would_create_cycle(step, trigger_id)):
                PipelineStepTrigger.objects.create(step=step, trigger_step_id=trigger_id)
        return step
