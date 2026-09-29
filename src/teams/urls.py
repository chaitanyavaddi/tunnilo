from django.urls import path
from teams import views

app_name = 'teams'

urlpatterns = [
    path('',                                    views.TeamListView.as_view(),         name='list'),
    path('new/',                                views.TeamCreateView.as_view(),       name='create'),
    path('<slug:team_slug>/',                   views.TeamDetailView.as_view(),       name='detail'),
    path('<slug:team_slug>/edit/',               views.TeamEditView.as_view(),         name='edit'),
    path('<slug:team_slug>/delete/',             views.TeamDeleteView.as_view(),       name='delete'),
    path('<slug:team_slug>/members/add/',        views.TeamMemberAddView.as_view(),    name='member_add'),
    path('<slug:team_slug>/members/<int:user_id>/role/', views.TeamMemberRoleView.as_view(), name='member_role'),
    path('<slug:team_slug>/members/<int:user_id>/remove/', views.TeamMemberRemoveView.as_view(), name='member_remove'),
    path('<slug:team_slug>/set-current/',        views.SetCurrentTeamView.as_view(),   name='set_current'),
]
