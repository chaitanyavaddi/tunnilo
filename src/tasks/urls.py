from django.urls import path

from tasks import views

app_name = 'tasks'

# `new/` and the `<ref>/…` actions are all listed before the bare `<str:ref>/`,
# which would otherwise match them as refs.
urlpatterns = [
    path('',                    views.TaskBoardView.as_view(),        name='board'),
    path('new/',                views.TaskCreateView.as_view(),       name='board_create'),
    path('<str:ref>/status/',   views.TaskStatusUpdateView.as_view(), name='update_status'),
    path('<str:ref>/stream/',   views.TaskStreamView.as_view(),       name='stream'),
    path('<str:ref>/schedule/', views.TaskScheduleView.as_view(),     name='schedule'),
    path('<str:ref>/delete/',   views.TaskDeleteView.as_view(),       name='delete'),
    path('<str:ref>/',          views.TaskDetailView.as_view(),       name='detail'),
]
