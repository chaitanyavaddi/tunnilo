from django.urls import path

from agents import views

app_name = 'agents'

# `folders/` and `new-draft/` come before the slug route — a bare <slug> would
# happily swallow either and route it at an agent of that name.
urlpatterns = [
    path('',           views.AgentWorkspaceView.as_view(),   name='list'),
    path('new-draft/', views.AgentDraftCreateView.as_view(), name='create_draft'),
    path('new/',       views.AgentCreateView.as_view(),      name='create'),

    path('folders/new/',                    views.AgentFolderCreateView.as_view(), name='folder_create'),
    path('folders/<int:folder_id>/rename/', views.AgentFolderRenameView.as_view(), name='folder_rename'),
    path('folders/<int:folder_id>/delete/', views.AgentFolderDeleteView.as_view(), name='folder_delete'),

    path('<slug:agent_slug>/',         views.AgentDetailView.as_view(),         name='detail'),
    path('<slug:agent_slug>/config/',  views.AgentConfigAutosaveView.as_view(), name='config'),
    path('<slug:agent_slug>/publish/', views.AgentPublishView.as_view(),        name='publish'),
    path('<slug:agent_slug>/move/',    views.AgentMoveView.as_view(),           name='move'),
    path('<slug:agent_slug>/delete/',  views.AgentDeleteView.as_view(),         name='delete'),

    path('<slug:agent_slug>/operations/new/',    views.OperationCreateView.as_view(), name='operation_create'),
    path('<slug:agent_slug>/operations/toggle/', views.OperationToggleView.as_view(), name='operation_toggle'),
    path('<slug:agent_slug>/operations/<slug:operation_slug>/tools/attach/',
         views.OperationToolAttachView.as_view(), name='operation_tool_attach'),
    path('<slug:agent_slug>/operations/delete/', views.OperationDeleteView.as_view(), name='operation_delete'),

    # The operation editor is its own page, reached by clicking a row.
    path('<slug:agent_slug>/operations/<slug:operation_slug>/',
         views.OperationEditorView.as_view(), name='operation'),
    path('<slug:agent_slug>/operations/<slug:operation_slug>/save/',
         views.OperationAutosaveView.as_view(), name='operation_save'),
]
