"""A conversation's own endpoints.

Every conversation here is either a ticket's or an agent's test bench. There
is no group channel, and no group: the talking happens on the task, which is
what the work actually is.
"""
from django.urls import path

from chats import views

app_name = 'chats'

urlpatterns = [
    path('chats/pane/<uuid:public_id>/', views.ChatPaneView.as_view(),   name='pane'),
    path('chats/new/<uuid:public_id>/',  views.ChatCreateView.as_view(), name='create'),
    path('chats/<int:chat_id>/send/',     views.ChatSendView.as_view(),   name='send'),
    path('chats/<int:chat_id>/resume/',   views.ChatResumeView.as_view(), name='resume'),
    path('chats/<int:chat_id>/access-request/', views.ChatAccessRequestView.as_view(),
         name='access_request'),
    path('chats/<int:chat_id>/clear/',    views.ChatClearView.as_view(),  name='clear'),
    path('chats/<int:chat_id>/delete/',   views.ChatDeleteView.as_view(), name='delete'),
]
