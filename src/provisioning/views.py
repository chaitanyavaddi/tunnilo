from django.contrib import messages
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views import View

from provisioning.mixins import PlatformPermissionRequiredMixin
from provisioning.schemas import CrewDefinitionSchema, PlatformAgentSchema
from provisioning.service import PlatformService
from utils.view_helper import redirect_to

TEMPLATE_OVERVIEW   = 'pages/platform/platform_overview.html'
TEMPLATE_AGENT_EDIT = 'pages/platform/platform_agent_edit.html'
TEMPLATE_CREW_EDIT  = 'pages/platform/platform_crew_edit.html'


class PlatformRailMixin:
    """Both sides of the rail, on every page in this section."""

    def rail(self, request):
        return {
            'platform_agents': PlatformService.agents(request.org),
            'crews': PlatformService.crews(request.org),
        }


class PlatformOverviewView(PlatformPermissionRequiredMixin, PlatformRailMixin, View):
    def get(self, request):
        return render(request, TEMPLATE_OVERVIEW, self.rail(request))


class PlatformAgentEditView(PlatformPermissionRequiredMixin, PlatformRailMixin, View):
    permission_required = 'provisioning.edit_platform'

    def get(self, request, agent_slug):
        agent = self._agent(request, agent_slug)
        return render(request, TEMPLATE_AGENT_EDIT, {
            **self.rail(request), 'agent': agent, 'data': agent,
            'playbooks': PlatformService.playbooks(agent),
        })

    def post(self, request, agent_slug):
        agent = self._agent(request, agent_slug)
        data = PlatformAgentSchema.from_post(request)
        if not data.is_valid():
            return render(request, TEMPLATE_AGENT_EDIT, {
                **self.rail(request), 'agent': agent, 'data': data,
                'playbooks': PlatformService.playbooks(agent),
            })
        PlatformService.update_agent(agent, data)
        messages.success(request, f'{agent.name} updated')
        return redirect_to(request, reverse('platform:agent_edit',
                                            kwargs={'agent_slug': agent.slug}))

    def _agent(self, request, slug):
        agent = PlatformService.agent(request.org, slug)
        if agent is None:
            raise Http404
        return agent


class PlatformCrewEditView(PlatformPermissionRequiredMixin, PlatformRailMixin, View):
    permission_required = 'provisioning.edit_platform'

    def get(self, request, key):
        definition = self._crew(request, key)
        return render(request, TEMPLATE_CREW_EDIT, {
            **self.rail(request), 'crew': definition, 'data': definition,
        })

    def post(self, request, key):
        definition = self._crew(request, key)
        data = CrewDefinitionSchema.from_post(request)
        if not data.is_valid():
            return render(request, TEMPLATE_CREW_EDIT, {
                **self.rail(request), 'crew': definition, 'data': data,
            })
        PlatformService.update_crew(definition, data)
        messages.success(request, f'{definition.name} updated')
        return redirect_to(request, reverse('platform:crew_edit', kwargs={'key': key}))

    def _crew(self, request, key):
        definition = PlatformService.crew(request.org, key)
        if definition is None:
            raise Http404
        return definition


class PlatformCrewResetView(PlatformPermissionRequiredMixin, View):
    permission_required = 'provisioning.edit_platform'

    def post(self, request, key):
        definition = PlatformService.crew(request.org, key)
        if definition is None:
            raise Http404
        PlatformService.reset_crew(definition)
        messages.success(request, f'{definition.name} restored to the platform default')
        return redirect_to(request, reverse('platform:crew_edit', kwargs={'key': key}))
