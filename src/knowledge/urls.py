from django.urls import path
from knowledge import dialog, views

app_name = 'knowledge'

urlpatterns = [
    path('',                          views.KnowledgeSourceListView.as_view(),   name='list'),
    path('new/',                       views.KnowledgeSourceCreateView.as_view(), name='create'),

    path('add/',                       dialog.AddDialogView.as_view(),      name='add_dialog'),
    path('add/files/',                 dialog.AddFilesView.as_view(),       name='add_files'),
    path('add/links/',                 dialog.AddLinksView.as_view(),       name='add_links'),
    path('add/website/find/',          dialog.DiscoverPagesView.as_view(),  name='discover_pages'),
    path('add/website/',               dialog.AddWebsiteView.as_view(),     name='add_website'),
    path('add/text/',                  dialog.AddTextView.as_view(),        name='add_text'),
    path('add/<int:pk>/remove/',       dialog.DiscardDraftView.as_view(),   name='discard_draft'),
    path('add/commit/',                dialog.CommitDraftsView.as_view(),   name='commit_drafts'),

    path('folders/new/',               views.FolderCreateView.as_view(),     name='folder_create'),
    path('folders/<int:folder_id>/rename/', views.FolderRenameView.as_view(), name='folder_rename'),
    path('folders/<int:folder_id>/delete/', views.FolderDeleteView.as_view(), name='folder_delete'),
    path('move/',                      views.SourceMoveView.as_view(),       name='move'),

    path('<slug:source_slug>/edit/',   views.KnowledgeSourceEditView.as_view(),   name='edit'),
    path('<slug:source_slug>/file/',   views.KnowledgeSourceFileView.as_view(),   name='file'),
    path('<slug:source_slug>/delete/', views.KnowledgeSourceDeleteView.as_view(), name='delete'),
]
