from django.contrib import messages
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from agents.models import AgentGroup
from core.mixins import OrgMemberRequiredMixin
from flows.mixins import PipelinePermissionRequiredMixin
from flows.schemas import PipelineCreateSchema, PipelineStepCreateSchema
from flows.service import PipelineService
from teams.service import TeamService
from utils.view_helper import htmx, redirect_to

TEMPLATE_LIST   = 'pages/pipelines/pipeline_list.html'
TEMPLATE_CREATE = 'pages/pipelines/pipeline_create.html'
TEMPLATE_DETAIL = 'pages/pipelines/pipeline_detail.html'
TEMPLATE_EDIT   = 'pages/pipelines/pipeline_edit.html'


class PipelineListView(OrgMemberRequiredMixin, View):
    def get(self, request):
        pipelines = PipelineService.get_pipelines(request.org)
        return render(request, TEMPLATE_LIST, {'pipelines': pipelines})


class PipelineCreateView(OrgMemberRequiredMixin, View):
    """Basic-info modal target — steps come after, on the detail page."""

    def get(self, request):
        return render(request, TEMPLATE_CREATE)

    def post(self, request):
        team = TeamService.get_current_team(request.org, request.user)
        if not team:
            messages.error(request, 'You need to be on a team before creating a pipeline')
            return redirect_to(request, reverse('pipelines:list'))

        data = PipelineCreateSchema.from_post(request)
        if not data.is_valid():
            return render(request, TEMPLATE_CREATE, {'data': data})

        if PipelineService.name_taken(request.org, data.name):
            messages.error(request, f'"{data.name}" already exists')
            return render(request, TEMPLATE_CREATE, {'data': data})

        pipeline = PipelineService.create_pipeline(request.org, team, request.user, data)
        messages.success(request, f'"{pipeline.name}" created')
        return redirect_to(request, reverse('pipelines:detail', kwargs={'pipeline_slug': pipeline.slug}))


class PipelineDetailView(PipelinePermissionRequiredMixin, View):
    permission_required = 'flows.view_pipeline'

    def get(self, request, pipeline_slug):
        return render(request, TEMPLATE_DETAIL, {
            'pipeline': self.pipeline,
            'pipelines': PipelineService.get_pipelines(request.org),
            'steps': self.pipeline.steps.all(),
            'groups': AgentGroup.objects.visible().filter(team=self.pipeline.team),
            'can_manage': request.user.has_perm('flows.edit_pipeline', self.pipeline),
        })


class PipelineEditView(PipelinePermissionRequiredMixin, View):
    permission_required = 'flows.edit_pipeline'

    def get(self, request, pipeline_slug):
        return render(request, TEMPLATE_EDIT, {
            'pipeline': self.pipeline, 'data': self.pipeline,
            'pipelines': PipelineService.get_pipelines(request.org),
        })

    def post(self, request, pipeline_slug):
        data = PipelineCreateSchema.from_post(request)
        if not data.is_valid_name():
            return render(request, TEMPLATE_EDIT, {
                'pipeline': self.pipeline, 'data': data,
                'pipelines': PipelineService.get_pipelines(request.org),
            })
        PipelineService.update_pipeline(self.pipeline, data)
        messages.success(request, 'Pipeline updated')
        return redirect_to(request, reverse('pipelines:detail', kwargs={'pipeline_slug': self.pipeline.slug}))


class PipelineDeleteView(PipelinePermissionRequiredMixin, View):
    permission_required = 'flows.delete_pipeline'

    def post(self, request, pipeline_slug):
        self.pipeline.delete()
        messages.success(request, 'Pipeline deleted')
        return redirect_to(request, reverse('pipelines:list'))


class PipelineStepCreateView(PipelinePermissionRequiredMixin, View):
    permission_required = 'flows.edit_pipeline'

    def post(self, request, pipeline_slug):
        data = PipelineStepCreateSchema.from_post(request)
        if data.is_valid():
            PipelineService.create_step(self.pipeline, data)
            messages.success(request, f'Step "{data.name}" added')
        return redirect_to(request, reverse('pipelines:detail', kwargs={'pipeline_slug': self.pipeline.slug}))


class PipelineStepDeleteView(PipelinePermissionRequiredMixin, View):
    permission_required = 'flows.edit_pipeline'

    def post(self, request, pipeline_slug, step_id):
        self.pipeline.steps.filter(pk=step_id).delete()
        messages.success(request, 'Step removed')
        return redirect_to(request, reverse('pipelines:detail', kwargs={'pipeline_slug': self.pipeline.slug}))
