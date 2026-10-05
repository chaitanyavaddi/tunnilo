from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from website import views as website_views

urlpatterns = [
    # Also registered in tunnel.urls (the bare-domain urlconf) — duplicating
    # it here, rather than trying to share one urlconf for both, is what
    # keeps /admin/ (including the django-q2 dashboard) reachable when
    # SINGLE_TENANT_SUBDOMAIN routes the bare host into this urlconf instead.
    path("admin/", admin.site.urls),
    path("favicon.svg", website_views.favicon_svg, name="favicon_svg"),
    # Uploaded media, on both urlconfs for the same reason /admin/ is.
    path("", include("core.media_urls")),
    # The component gallery (DEBUG only). See core.views.
    path("ui/", include("core.urls")),
    # Bare subdomain root → dashboard. authentication.urls (included at ""
    # below) only defines login/, signup/, … so without this an org's own
    # front door, http://<org>.<domain>/, 404s. Matches the empty path only,
    # so it can't shadow the auth routes underneath it.
    path("", RedirectView.as_view(pattern_name="dashboard_index", permanent=False), name="org_root"),
    path("dashboard/", include("dashboard.urls")),
    # The organization console — a peer of the team screens, not a page under
    # them. See dashboard.org_urls.
    path("org/", include("dashboard.org_urls")),
    path("teams/", include("teams.urls")),
    path("settings/", include("settings_ui.urls")),
    path("account/", include("users.urls")),
    # Before library/: the Operations half of the Library lives in the agents
    # app, which owns operations, and must not be read as a knowledge slug.
    path("library/operations/", include("agents.library_urls")),
    path("library/", include("knowledge.urls")),
    path("agents/", include("agents.urls")),
    path("channels/", include("channels.urls")),
    # Also registered in tunnel.urls, for the same reason /admin/ is: whichever
    # urlconf a deployment routes through, Slack's one callback URL has to
    # resolve, and it has to resolve under the same name.
    path("channels/", include("channels.webhook_urls")),
    path("tasks/", include("tasks.urls")),
    path("tools/", include("tools.urls")),
    # Team-level Integrations (narrowing). Org connect/availability stays at
    # /org/integrations/ — this is what a team admin opens from the sidebar.
    path("integrations/", include("dashboard.team_integration_urls")),
    # `flows` keeps the task lifecycle runtime (TaskFlow, FlowClaim, CrewRun)
    # and has no urlconf of its own — Pipeline's screens were replaced by
    # routines, which are a different shape entirely (see routines.models).
    path("routines/", include("routines.urls")),
    path("platform/", include("provisioning.urls")),
    path("", include("chats.urls")),
    path("", include("authentication.urls")),
]
