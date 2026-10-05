from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("why-tunnilo/", views.why, name="why"),
]
