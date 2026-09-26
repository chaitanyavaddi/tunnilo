from django.urls import path

from flows import views

app_name = 'pipelines'

urlpatterns = [
    path('',                                                  views.PipelineListView.as_view(),       name='list'),
    path('new/',                                              views.PipelineCreateView.as_view(),     name='create'),
    path('<slug:pipeline_slug>/',                             views.PipelineDetailView.as_view(),     name='detail'),
    path('<slug:pipeline_slug>/edit/',                        views.PipelineEditView.as_view(),       name='edit'),
    path('<slug:pipeline_slug>/delete/',                      views.PipelineDeleteView.as_view(),     name='delete'),
    path('<slug:pipeline_slug>/steps/new/',                   views.PipelineStepCreateView.as_view(), name='step_create'),
    path('<slug:pipeline_slug>/steps/<int:step_id>/delete/',  views.PipelineStepDeleteView.as_view(), name='step_delete'),
]
