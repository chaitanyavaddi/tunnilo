from django.urls import path

from users import views

app_name = 'users'

urlpatterns = [
    path('profile/', views.ProfileUpdateView.as_view(), name='profile_update'),
    path('avatar/', views.ProfileAvatarUploadView.as_view(), name='avatar_upload'),
    path('avatar/clear/', views.ProfileAvatarClearView.as_view(), name='avatar_clear'),
]
