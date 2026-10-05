from django.shortcuts import render
from django.urls import reverse
from django.views import View
from django.contrib import messages
from rules.contrib.views import PermissionRequiredMixin

from core.mixins import OrgMemberRequiredMixin
from knowledge.access import ScopeBlocked
from knowledge.mixins import KnowledgeSourcePermissionRequiredMixin
from knowledge.schemas import KnowledgeSourceCreateSchema, KnowledgeSourceEditSchema
from knowledge.service import KnowledgeService
from utils.view_helper import htmx, redirect_to

TEMPLATE_LIST   = 'pages/library/list.html'
TEMPLATE_EDIT   = 'pages/library/edit.html'


class KnowledgeSourceListView(OrgMemberRequiredMixin, View):
    def get(self, request):
        sources = KnowledgeService.get_sources(request.org)
        return render(request, TEMPLATE_LIST, {'sources': sources})


class KnowledgeSourceCreateView(PermissionRequiredMixin, View):
    permission_required = 'knowledge.create_source'

    def get_permission_object(self):
        return self.request.org

    def post(self, request):
        data = KnowledgeSourceCreateSchema.from_post(request)
        if not data.is_valid() or KnowledgeService.name_taken(request.org, data.name):
            if data.name:
                messages.error(request, f'"{data.name}" already exists')
            return redirect_to(request, reverse('knowledge:list'))

        source = KnowledgeService.create_source(request.org, request.user, data)
        messages.success(request, f'"{source.name}" created')
        return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': source.slug}))


class KnowledgeSourceEditView(KnowledgeSourcePermissionRequiredMixin, View):
    permission_required = 'knowledge.edit_source'

    def get(self, request, source_slug):
        return render(request, TEMPLATE_EDIT, {
            'source': self.source, 'data': self.source, 'sources': KnowledgeService.get_sources(request.org),
        })

    def post(self, request, source_slug):
        data = KnowledgeSourceEditSchema.from_post(request)
        if not data.is_valid():
            return render(request, TEMPLATE_EDIT, {
                'source': self.source, 'data': data, 'sources': KnowledgeService.get_sources(request.org),
            })
        KnowledgeService.update_source(self.source, data)
        messages.success(request, 'Knowledge source updated')
        return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': self.source.slug}))


class KnowledgeSourceDeleteView(KnowledgeSourcePermissionRequiredMixin, View):
    permission_required = 'knowledge.delete_source'

    def post(self, request, source_slug):
        try:
            KnowledgeService.delete(self.source)
        except ScopeBlocked as blocked:
            messages.error(request, str(blocked))
            return redirect_to(request, reverse('knowledge:edit', kwargs={'source_slug': source_slug}))
        messages.success(request, 'Knowledge source deleted')
        return redirect_to(request, reverse('knowledge:list'))
