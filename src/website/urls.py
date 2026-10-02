from django.urls import path
from . import views

urlpatterns = [
    path("robots.txt", views.main_robots_txt, name="main_robots_txt"),
]
