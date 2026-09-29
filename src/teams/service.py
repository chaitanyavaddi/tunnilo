from django.contrib.auth import get_user_model
from django.utils.text import slugify

from orgs.models import OrgMember
from teams.events import TeamEvents
from teams.models import Team, TeamMember


class TeamService:
    @staticmethod
    def get_teams(org):
        return Team.objects.filter(org=org).order_by('name')

    @staticmethod
    def teams_for_user(org, user):
        return Team.objects.filter(org=org, members__user=user).order_by('name')

    @staticmethod
    def get_team_members(team):
        return TeamMember.objects.filter(team=team).select_related('user').order_by('-role', 'user__email')

    @staticmethod
    def name_taken(org, name: str) -> bool:
        return Team.objects.filter(org=org, slug=slugify(name)).exists()

    @staticmethod
    def create_team(org, user, data):
        team = Team.objects.create(
            org=org,
            name=data.name,
            slug=slugify(data.name),
            bio=data.bio,
            created_by=user,
        )
        TeamMember.objects.create(team=team, user=user, role=TeamMember.Role.ADMIN)
        # The team's own manager agent is provisioned by a subscriber in
        # orchestration — a team is an entity, an agent with a playbook is not
        # this app's business.
        TeamEvents.created(team, actor=user)

        skipped = []
        User = get_user_model()
        for row in data.member_rows:
            if row.email.lower() == user.email.lower():
                continue  # creator is already the admin member
            candidate = User.objects.filter(email__iexact=row.email).first()
            is_org_member = candidate and OrgMember.objects.filter(org=org, user=candidate).exists()
            if not candidate or not is_org_member:
                skipped.append(row.email)
                continue
            TeamMember.objects.get_or_create(team=team, user=candidate, defaults={'role': row.role})

        TeamService.set_current_team(org, user, team)
        return team, skipped

    @staticmethod
    def get_current_team(org, user):
        """The persisted sidebar pick, if it's still valid (team still
        exists and the user is still on it) — otherwise the user's
        alphabetically-first team, or None if they're on no team at all."""
        membership = OrgMember.objects.filter(org=org, user=user).select_related('current_team').first()
        picked = membership.current_team if membership else None
        if picked and TeamMember.objects.filter(team=picked, user=user).exists():
            return picked
        return Team.objects.filter(org=org, members__user=user).order_by('name').first()

    @staticmethod
    def set_current_team(org, user, team):
        OrgMember.objects.filter(org=org, user=user).update(current_team=team)

    @staticmethod
    def update_team(team, data):
        team.name = data.name
        team.bio = data.bio
        team.save(update_fields=['name', 'bio', 'updated_at'])
        return team

    @staticmethod
    def already_member(team, user) -> bool:
        return TeamMember.objects.filter(team=team, user=user).exists()

    @staticmethod
    def add_member(team, user, role):
        return TeamMember.objects.create(team=team, user=user, role=role)

    @staticmethod
    def remove_member(team, user):
        TeamMember.objects.filter(team=team, user=user).delete()

    @staticmethod
    def update_member_role(team, user, role):
        """Change a member's role. Caller must guard last-admin demotion."""
        member = TeamMember.objects.filter(team=team, user=user).first()
        if member is None:
            return None
        member.role = role
        member.save(update_fields=['role'])
        return member

    @staticmethod
    def is_last_admin(team, user) -> bool:
        member = TeamMember.objects.filter(team=team, user=user).first()
        if not member or member.role != TeamMember.Role.ADMIN:
            return False
        return TeamMember.objects.filter(team=team, role=TeamMember.Role.ADMIN).count() <= 1

    @staticmethod
    def available_org_members(team):
        """Org members not yet on this team — the only valid candidates to
        add, since org membership is a prerequisite for team membership."""
        existing_user_ids = TeamMember.objects.filter(team=team).values_list('user_id', flat=True)
        return OrgMember.objects.filter(org=team.org).exclude(user_id__in=existing_user_ids).select_related('user')
