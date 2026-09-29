"""Team Integrations — mounted at /integrations/ by tunnel.urls_org.

Peer of /tasks/ and /library/, not under /org/: the team screen narrows what
the org console already connected. See team_integration_views.
"""
from django.urls import path

from dashboard import team_integration_views as views

urlpatterns = [
    path('', views.TeamIntegrationsView.as_view(), name='team_integrations'),
    path('connect/', views.TeamConnectView.as_view(), name='team_integration_connect'),
    path('disconnect/', views.TeamDisconnectView.as_view(), name='team_integration_disconnect'),
    path('request/', views.TeamRequestAccessView.as_view(), name='team_integration_request'),
    path('tools/<int:tool_id>/toggle/', views.TeamToolToggleView.as_view(), name='team_tool_toggle'),
    path('tools/<int:tool_id>/approval/', views.TeamToolApprovalView.as_view(), name='team_tool_approval'),
]
