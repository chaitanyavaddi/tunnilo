import json

from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from django_q.tasks import async_task
from rules.contrib.views import PermissionRequiredMixin

from channels import catalogue
from channels.connections.slack import SlackChannelConnection
from channels.mixins import ChannelConnectionPermissionRequiredMixin
from channels.schemas import SlackConnectSchema
from channels.service import ChannelConnectionService
from core.mixins import OrgMemberRequiredMixin
from utils.view_helper import redirect_to

TEMPLATE_LIST          = 'pages/channels/channel_list.html'
TEMPLATE_SLACK_CONNECT = 'pages/channels/slack_connect.html'


class ChannelListView(OrgMemberRequiredMixin, View):
    def get(self, request):
        return render(request, TEMPLATE_LIST, {
            'entries': catalogue.listing(request.org),
            'can_manage': request.user.has_perm('channels.manage_connection', request.org),
            'slack_webhook_url': _webhook_url(request),
        })


def _webhook_url(request) -> str:
    """The one URL every workspace posts to.

    Built from the main domain rather than from this request's host: the page
    is being read on an org subdomain, but a Slack app has a single Request
    URL and the org is resolved from the workspace id, not the hostname.
    """
    path = reverse('channel_webhooks:slack')
    return f'{request.scheme}://{settings.MAIN_DOMAIN}{path}'


class SlackConnectView(PermissionRequiredMixin, View):
    """Basic-info modal target, mirrors ToolCreateView — full page reload on
    submit; falls back to a plain page (not the modal) on validation error."""
    permission_required = 'channels.manage_connection'

    def get_permission_object(self):
        return self.request.org

    def get(self, request):
        return render(request, TEMPLATE_SLACK_CONNECT)

    def post(self, request):
        data = SlackConnectSchema.from_post(request)
        if not data.is_valid():
            return render(request, TEMPLATE_SLACK_CONNECT, {'data': data})

        connection = ChannelConnectionService.connect_slack(request.org, request.user, data)
        if connection is None:
            messages.error(request, "Couldn't verify that bot token with Slack — check it and try again.")
            return render(request, TEMPLATE_SLACK_CONNECT, {'data': data})

        messages.success(request, "Slack connected — copy the webhook URL on its card into your Slack app's Event Subscriptions.")
        return redirect_to(request, reverse('channels:list'))


class ChannelDisconnectView(ChannelConnectionPermissionRequiredMixin, View):
    permission_required = 'channels.disconnect_connection'

    def post(self, request, platform):
        self.connection.delete()
        messages.success(request, f'{self.connection.get_platform_display()} disconnected')
        return redirect_to(request, reverse('channels:list'))


@method_decorator(csrf_exempt, name='dispatch')
class SlackWebhookView(View):
    """Slack's Events API callback — no login, no CSRF (Slack can't carry our
    cookies), authenticated instead by Slack's own request signature.

    The org comes from Slack's own `team_id`, never from the URL. One Slack
    app serves every workspace and posts to one endpoint, so the hostname
    cannot say whose event this is; the workspace id can, because connecting
    Slack stores the id Slack itself reported (ChannelConnectionService).

    It verifies and enqueues, nothing more. Resolving who sent the message
    costs a round-trip to Slack's own API and answering it costs a crew
    kickoff — both far past the ~3s Slack waits before retrying.
    """

    def post(self, request):
        try:
            payload = json.loads(request.body or b'{}')
        except ValueError:
            return HttpResponse(status=400)

        # Reading the body before verifying is not trusting it: the team_id is
        # only used to look up which signing secret to check against, and a
        # forged id simply finds a connection whose secret will not match.
        if payload.get('type') == 'url_verification':
            return self._challenge(request, payload)

        row = ChannelConnectionService.for_slack_team(payload.get('team_id', ''))
        if row is None:
            return HttpResponse(status=404)
        if not SlackChannelConnection(row).verify(request):
            return HttpResponse(status=401)

        if payload.get('type') == 'event_callback':
            async_task('channels.tasks.receive_callback',
                       connection_id=row.pk, callback=payload)
        return HttpResponse(status=200)

    def _challenge(self, request, payload):
        """Slack's one-off endpoint handshake, which carries no team_id.

        Checked against every workspace we know, so the reply still proves we
        hold somebody's signing secret rather than answering anyone who asks.
        """
        for row in ChannelConnectionService.slack_connections():
            if SlackChannelConnection(row).verify(request):
                return JsonResponse({'challenge': payload.get('challenge', '')})
        return HttpResponse(status=401)
