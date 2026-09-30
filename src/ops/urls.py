from django.urls import path

from ops import views

app_name = 'ops'

urlpatterns = [
    path('', views.OpsDashboardView.as_view(), name='dashboard'),
    path('stream/', views.OpsStreamView.as_view(), name='stream'),
]
