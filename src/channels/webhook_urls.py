"""Platform callbacks, which are not org-scoped.

Separate from channels.urls because everything there is a page behind a login
on an org's subdomain, and these are the opposite: no session, no subdomain,
authenticated by the platform's own request signature. Included from both
urlconfs so one callback URL works however the app is hosted.
"""
from django.urls import path

from channels import views

app_name = 'channel_webhooks'

urlpatterns = [
    path('webhook/slack/', views.SlackWebhookView.as_view(), name='slack'),
]
