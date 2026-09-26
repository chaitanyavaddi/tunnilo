from django.urls import path

from provisioning import views

app_name = 'platform'

urlpatterns = [
    path('',                            views.PlatformOverviewView.as_view(),  name='overview'),
    path('agents/<slug:agent_slug>/',   views.PlatformAgentEditView.as_view(), name='agent_edit'),
    path('crews/<str:key>/',            views.PlatformCrewEditView.as_view(),  name='crew_edit'),
    path('crews/<str:key>/reset/',      views.PlatformCrewResetView.as_view(), name='crew_reset'),
]
