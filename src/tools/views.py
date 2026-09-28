"""Composio connect flow and the per-action checkboxes.

The connect flow is a redirect out (to Composio's Connect Link) and a
redirect back in (to `next`, wherever the "+ Add tool" button was pressed
from) — no polling and no server-side wait, because Composio appends
`status` and `connected_account_id` to the callback URL itself once the
person finishes authorizing (docs.composio.dev/docs/authentication/
manually-authenticating.md), which is the whole of what this needs to know.
"""
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from tools.composio_service import ComposioService
from tools.models import Tool
from utils.view_helper import safe_path


class ToolConnectView(OrgMemberRequiredMixin, View):
    def post(self, request):
        toolkit_slug = request.POST.get('toolkit', '')
        if toolkit_slug not in {t['slug'] for t in ComposioService.available_toolkits(request.org)}:
            raise Http404('No such toolkit')

        next_url = safe_path(request.POST.get('next', '')) or '/'
        callback_url = request.build_absolute_uri(
            f"{reverse('tools:connect_callback')}?toolkit={toolkit_slug}&next={next_url}")
        redirect_url = ComposioService.start_connect(request.org, toolkit_slug, callback_url)
        return redirect(redirect_url)


class ToolConnectCallbackView(OrgMemberRequiredMixin, View):
    def get(self, request):
        toolkit_slug = request.GET.get('toolkit', '')
        next_url = safe_path(request.GET.get('next', '')) or '/'
        if request.GET.get('status') == 'success':
            connected_account_id = request.GET.get('connected_account_id', '')
            ComposioService.complete_connect(request.org, request.user, toolkit_slug, connected_account_id)
        return redirect(next_url)


class ToolActionToggleView(OrgMemberRequiredMixin, View):
    def post(self, request, tool_id):
        tool = Tool.objects.filter(pk=tool_id, org=request.org, kind=Tool.Kind.COMPOSIO).first()
        if tool is None:
            raise Http404('No such tool')
        action_slug = request.POST.get('action', '')
        enabled = request.POST.get('enabled') == 'true'
        tool = ComposioService.set_action_enabled(tool, action_slug, enabled)
        return JsonResponse({'enabled_actions': sorted(ComposioService.enabled_actions(tool))})
