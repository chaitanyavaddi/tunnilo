from django.urls import path

from routines import views

app_name = 'routines'

# Static prefixes (`new/`) come before the UUID routine routes — same
# reasoning as agents.urls: an opaque id so a rename never breaks a bookmark
# and a routine can't be enumerated by guessing slugs.
urlpatterns = [
    path('', views.RoutineListView.as_view(), name='list'),
    path('new/', views.RoutineCreateView.as_view(), name='create'),
    path('<uuid:public_id>/publish/', views.RoutinePublishView.as_view(), name='publish'),
    path('<uuid:public_id>/pause/', views.RoutinePauseView.as_view(), name='pause'),
    path('<uuid:public_id>/run/', views.RoutineRunNowView.as_view(), name='run_now'),
    path('<uuid:public_id>/trigger/', views.RoutineTriggerUpdateView.as_view(), name='trigger_update'),
    path('<uuid:public_id>/steps/add/', views.RoutineStepAddView.as_view(), name='step_add'),
    path('<uuid:public_id>/steps/reorder/', views.RoutineStepReorderView.as_view(), name='step_reorder'),
    path('<uuid:public_id>/steps/<int:step_id>/', views.RoutineStepUpdateView.as_view(), name='step_update'),
    path('<uuid:public_id>/steps/<int:step_id>/delete/', views.RoutineStepDeleteView.as_view(), name='step_delete'),
]
