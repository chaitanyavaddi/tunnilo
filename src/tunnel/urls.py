from django.contrib import admin
from django.urls import path, include
from django.views.defaults import page_not_found, permission_denied
from django.views.generic import RedirectView
from website import views as website_views

handler404 = lambda request, exception: page_not_found(request, exception, template_name='pages/errors/404.html')
handler403 = lambda request, exception: permission_denied(request, exception, template_name='pages/errors/403.html')

urlpatterns = [
    path("admin/", admin.site.urls),
    path("favicon.svg", website_views.favicon_svg, name="favicon_svg"),
    # Uploaded media, on both urlconfs for the same reason /admin/ is.
    path("", include("core.media_urls")),
    # The component gallery (DEBUG only). See core.views.
    path("ui/", include("core.urls")),
    # One Slack app, one callback URL, every workspace. The org comes from
    # Slack's own team_id (see channels.views.SlackWebhookView), so this has
    # to be reachable on the bare domain and not only under an org subdomain.
    path("channels/", include("channels.webhook_urls")),
    path("", include("website.urls")),
    path("", include("marketing.urls")),
    path("", include("authentication.urls")),
    # The console — every workspace you belong to, on the main domain. Absent
    # from tunnel.urls_org on purpose: a console rendered inside one tenant
    # would be a contradiction.
    path("console/", include("orgs.urls")),
    path("orgs/", RedirectView.as_view(url="/console/")),
    # Platform staff control room — cross-org queue + task journey visibility.
    path("ops/", include("ops.urls")),
]
