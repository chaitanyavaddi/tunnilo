from django.urls import path

from tools import views

app_name = 'tools'

urlpatterns = [
    path('connect/',          views.ToolConnectView.as_view(),         name='connect'),
    path('connect/callback/', views.ToolConnectCallbackView.as_view(), name='connect_callback'),
    path('<int:tool_id>/actions/toggle/', views.ToolActionToggleView.as_view(), name='action_toggle'),
]
