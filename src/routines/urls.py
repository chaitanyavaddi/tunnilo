from django.urls import path

from routines import views

app_name = 'routines'

urlpatterns = [
    path('', views.RoutineListView.as_view(), name='list'),
    path('new/', views.RoutineCreateView.as_view(), name='create'),
    path('<slug:slug>/publish/', views.RoutinePublishView.as_view(), name='publish'),
    path('<slug:slug>/pause/', views.RoutinePauseView.as_view(), name='pause'),
    path('<slug:slug>/run/', views.RoutineRunNowView.as_view(), name='run_now'),
    path('<slug:slug>/trigger/', views.RoutineTriggerUpdateView.as_view(), name='trigger_update'),
    path('<slug:slug>/steps/add/', views.RoutineStepAddView.as_view(), name='step_add'),
    path('<slug:slug>/steps/reorder/', views.RoutineStepReorderView.as_view(), name='step_reorder'),
    path('<slug:slug>/steps/<int:step_id>/', views.RoutineStepUpdateView.as_view(), name='step_update'),
    path('<slug:slug>/steps/<int:step_id>/delete/', views.RoutineStepDeleteView.as_view(), name='step_delete'),
]
