from django.urls import path
from knowledge import views

app_name = 'knowledge'

urlpatterns = [
    path('',                          views.KnowledgeSourceListView.as_view(),   name='list'),
    path('new/',                       views.KnowledgeSourceCreateView.as_view(), name='create'),
    path('<slug:source_slug>/edit/',   views.KnowledgeSourceEditView.as_view(),   name='edit'),
    path('<slug:source_slug>/file/',   views.KnowledgeSourceFileView.as_view(),   name='file'),
    path('<slug:source_slug>/delete/', views.KnowledgeSourceDeleteView.as_view(), name='delete'),
]
