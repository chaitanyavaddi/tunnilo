from django.urls import path

from settings_ui import views

app_name = 'settings_ui'

urlpatterns = [
    path('modal/', views.SettingsModalView.as_view(), name='modal'),
    path('pane/', views.SettingsPaneView.as_view(), name='pane'),
]
