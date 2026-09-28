"""The organization console's routes, mounted at /org/ by tunnel.urls_org.

Its own module rather than a second list inside dashboard.urls, because an
`include()` takes a module's `urlpatterns` and there can only be one of those.

Mounted under /org/ rather than /dashboard/org/: the console is a peer of the
team screens, not a page inside them, and stepping *up* a level in the rail
should not read as stepping deeper in the URL.
"""
from django.urls import path

from . import integration_views as integrations
from . import org_views as org

urlpatterns = [
    path("",           org.OverviewView.as_view(),  name="org_overview"),
    path("members/",   org.MembersView.as_view(),   name="org_members"),
    path("approvals/", org.ApprovalsView.as_view(), name="org_approvals"),
    path("audit/",     org.AuditView.as_view(),     name="org_audit"),
    path("billing/",   org.BillingView.as_view(),   name="org_billing"),

    path("integrations/",          integrations.IntegrationsView.as_view(),     name="org_integrations"),
    path("integrations/connect/",  integrations.ConnectView.as_view(),          name="org_integration_connect"),
    path("integrations/callback/", integrations.ConnectCallbackView.as_view(),  name="org_integration_callback"),

    path("integrations/<int:integration_id>/availability/", integrations.AvailabilityView.as_view(), name="org_integration_availability"),
    path("integrations/<int:integration_id>/select-all/",   integrations.SelectAllView.as_view(),    name="org_integration_select_all"),
    path("integrations/tools/<int:tool_id>/toggle/",        integrations.ToolToggleView.as_view(),   name="org_tool_toggle"),
    path("integrations/tools/<int:tool_id>/approval/",      integrations.ToolApprovalView.as_view(), name="org_tool_approval"),
]
