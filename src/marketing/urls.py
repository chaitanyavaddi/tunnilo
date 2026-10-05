from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("why-tunnilo/", views.why, name="why"),
    path("see-tunnilo/", views.see_tunnilo, name="see_tunnilo"),
    path("book-a-demo/", views.book_demo, name="book_demo"),
    path("privacy/", views.privacy, name="privacy"),
    path("terms/", views.terms, name="terms"),
]
