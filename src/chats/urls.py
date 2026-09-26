"""A conversation's own endpoints.

Every conversation here is either a ticket's or an agent's test bench. There
is no group channel any more — a group is a roster (agents.AgentGroup) and the
talking happens on the task.
"""
from django.urls import path

from chats import views

app_name = 'chats'

urlpatterns = [
    path('chats/pane/<slug:agent_slug>/', views.ChatPaneView.as_view(),   name='pane'),
    path('chats/new/<slug:agent_slug>/',  views.ChatCreateView.as_view(), name='create'),
    path('chats/<int:chat_id>/send/',     views.ChatSendView.as_view(),   name='send'),
    path('chats/<int:chat_id>/resume/',   views.ChatResumeView.as_view(), name='resume'),
    path('chats/<int:chat_id>/delete/',   views.ChatDeleteView.as_view(), name='delete'),
]
