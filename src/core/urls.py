from django.urls import path

from core import views

app_name = 'ui'

urlpatterns = [
    path('gallery/', views.GalleryView.as_view(), name='gallery'),
]
