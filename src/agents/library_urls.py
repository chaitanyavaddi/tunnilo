from django.urls import path

from agents import library_views as views

app_name = 'library_ops'

urlpatterns = [
    path('',                        views.LibraryOperationListView.as_view(),   name='list'),
    path('new/',                    views.LibraryOperationCreateView.as_view(), name='create'),
    path('move/',                   views.LibraryOperationMoveView.as_view(),   name='move'),
    path('folders/new/',            views.LibraryFolderCreateView.as_view(),    name='folder_create'),
    path('<uuid:public_id>/',       views.LibraryOperationEditView.as_view(),   name='edit'),
]
