from django.urls import path

from channels import views

app_name = 'channels'

# Platform callbacks are not here — they are not org-scoped and are mounted on
# both urlconfs at the same namespace. See channels.webhook_urls.
urlpatterns = [
    path('',                           views.ChannelListView.as_view(),       name='list'),
    path('slack/connect/',             views.SlackConnectView.as_view(),      name='slack_connect'),
    path('<str:platform>/disconnect/', views.ChannelDisconnectView.as_view(), name='disconnect'),
]
