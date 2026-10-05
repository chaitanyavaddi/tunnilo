from django.urls import path

from agents import library_views, views

app_name = 'agents'

# Static prefixes (`folders/`, `new-draft/`, `ops/`, `new/`) come before the
# UUID agent routes. Agent and operation pages both use opaque UUIDs so a
# rename never breaks a bookmark and sequential/slug ids cannot be guessed.
urlpatterns = [
    path('',           views.AgentWorkspaceView.as_view(),   name='list'),
    path('new-draft/', views.AgentDraftCreateView.as_view(), name='create_draft'),
    path('new/',       views.AgentCreateView.as_view(),      name='create'),

    path('folders/new/',                    views.AgentFolderCreateView.as_view(), name='folder_create'),
    path('folders/<int:folder_id>/rename/', views.AgentFolderRenameView.as_view(), name='folder_rename'),
    path('folders/<int:folder_id>/delete/', views.AgentFolderDeleteView.as_view(), name='folder_delete'),

    path('ops/<uuid:public_id>/save/',
         views.OperationAutosaveView.as_view(), name='operation_save'),
    path('ops/<uuid:public_id>/prompt/',
         views.OperationPromptView.as_view(), name='operation_prompt'),
    path('ops/<uuid:public_id>/promote/',
         library_views.OperationPromoteView.as_view(), name='operation_promote'),
    path('ops/<uuid:public_id>/detach/',
         library_views.OperationDetachView.as_view(), name='operation_detach'),
    path('ops/<uuid:public_id>/knowledge/attach/',
         views.OperationKnowledgeAttachView.as_view(), name='operation_knowledge_attach'),
    path('ops/<uuid:public_id>/tools/attach/',
         views.OperationToolAttachView.as_view(), name='operation_tool_attach'),
    path('ops/<uuid:public_id>/',
         views.OperationEditorView.as_view(), name='operation'),

    path('<uuid:public_id>/',         views.AgentDetailView.as_view(),         name='detail'),
    path('<uuid:public_id>/config/',  views.AgentConfigAutosaveView.as_view(), name='config'),
    path('<uuid:public_id>/publish/', views.AgentPublishView.as_view(),        name='publish'),
    path('<uuid:public_id>/move/',    views.AgentMoveView.as_view(),           name='move'),
    path('<uuid:public_id>/delete/',  views.AgentDeleteView.as_view(),         name='delete'),

    path('<uuid:public_id>/operations/link/',   library_views.AgentLinkLibraryOperationView.as_view(), name='operation_link'),
    path('<uuid:public_id>/operations/new/',    views.OperationCreateView.as_view(), name='operation_create'),
    path('<uuid:public_id>/operations/toggle/', views.OperationToggleView.as_view(), name='operation_toggle'),
    path('<uuid:public_id>/operations/delete/', views.OperationDeleteView.as_view(), name='operation_delete'),
]
