from django.urls import path

from agents import group_views, views

app_name = 'agents'

# `folders/`, `groups/` and `new/` come before the slug route — a bare <slug>
# would happily swallow any of them and route them at an agent of that name.
urlpatterns = [
    path('',             views.AgentWorkspaceView.as_view(),   name='list'),
    path('new/',         views.AgentCreateView.as_view(),      name='create'),
    path('new-draft/',   views.AgentDraftCreateView.as_view(), name='create_draft'),

    path('folders/new/',                    views.AgentFolderCreateView.as_view(), name='folder_create'),
    path('folders/<int:folder_id>/rename/', views.AgentFolderRenameView.as_view(), name='folder_rename'),
    path('folders/<int:folder_id>/delete/', views.AgentFolderDeleteView.as_view(), name='folder_delete'),

    # The roster registry. Its own URL space under /agents/ because a group is
    # a list of agents and nothing else — it has no surface of its own to live
    # at the org root for.
    path('groups/',                            group_views.AgentGroupListView.as_view(),   name='group_list'),
    path('groups/new/',                        group_views.AgentGroupCreateView.as_view(), name='group_create'),
    path('groups/<slug:group_slug>/',          group_views.AgentGroupDetailView.as_view(), name='group_detail'),
    path('groups/<slug:group_slug>/save/',     group_views.AgentGroupSaveView.as_view(),   name='group_save'),
    path('groups/<slug:group_slug>/member/',   group_views.AgentGroupMemberToggleView.as_view(), name='group_member'),
    path('groups/<slug:group_slug>/delete/',   group_views.AgentGroupDeleteView.as_view(), name='group_delete'),

    path('<slug:agent_slug>/',          views.AgentDetailView.as_view(),         name='detail'),
    path('<slug:agent_slug>/move/',     views.AgentMoveView.as_view(),           name='move'),
    path('<slug:agent_slug>/property/', views.AgentPropertyUpdateView.as_view(), name='property'),
    path('<slug:agent_slug>/run/',      views.AgentRunView.as_view(),            name='run'),
    path('<slug:agent_slug>/identity/', views.AgentIdentityAutosaveView.as_view(), name='identity_autosave'),
    path('<slug:agent_slug>/delete/',   views.AgentDeleteView.as_view(),         name='delete'),

    path('<slug:agent_slug>/operations/new/',       views.OperationCreateView.as_view(),   name='operation_create'),
    path('<slug:agent_slug>/operations/save/',      views.OperationSaveView.as_view(),     name='operation_save'),
    path('<slug:agent_slug>/operations/toggle/',    views.OperationToggleView.as_view(),   name='operation_toggle'),
    path('<slug:agent_slug>/operations/delete/',    views.OperationDeleteView.as_view(),   name='operation_delete'),
    path('<slug:agent_slug>/operations/resource/',  views.OperationResourceToggleView.as_view(), name='operation_resource'),
    # Made where they are needed. A tool or a source that only exists after a
    # trip to another page is one nobody adds while writing an instruction.
    path('<slug:agent_slug>/operations/resource/new/', views.OperationResourceCreateView.as_view(), name='operation_resource_create'),
]
