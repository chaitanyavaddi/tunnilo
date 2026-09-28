from django.urls import path

from tasks import views

app_name = 'tasks'

# `new/` is listed before the bare `<ref>/`, which would otherwise match it.
urlpatterns = [
    path('',                  views.TaskBoardView.as_view(),        name='board'),
    path('new/',              views.TaskCreateView.as_view(),       name='board_create'),
    path('attachments/upload/', views.TaskAttachmentUploadView.as_view(), name='attachment_upload'),
    path('attachments/<int:pk>/delete/', views.TaskAttachmentDeleteView.as_view(), name='attachment_delete'),
    path('approvals/<int:pk>/decide/', views.ApprovalDecideView.as_view(), name='approval_decide'),
    path('<str:ref>/status/', views.TaskStatusUpdateView.as_view(), name='update_status'),
    path('<str:ref>/agents/', views.TaskAgentsUpdateView.as_view(), name='update_agents'),
    path('<str:ref>/convert-to-routine/', views.TaskConvertToRoutineView.as_view(), name='convert_to_routine'),
    path('<str:ref>/reply/',  views.TaskReplyView.as_view(),        name='reply'),
    path('<str:ref>/stream/', views.TaskStreamView.as_view(),       name='stream'),
    path('<str:ref>/delete/', views.TaskDeleteView.as_view(),       name='delete'),
    path('<str:ref>/',        views.TaskDetailView.as_view(),       name='detail'),
]
