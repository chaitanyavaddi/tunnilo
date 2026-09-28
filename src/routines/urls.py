from django.urls import path

from routines import views

app_name = 'routines'

urlpatterns = [
    path('',    views.RoutineListView.as_view(),   name='list'),
    path('new/', views.RoutineCreateView.as_view(), name='create'),
]
