from dataclasses import dataclass
from django.contrib import messages


@dataclass
class TeamMemberRow:
    email: str
    role: str


@dataclass
class TeamCreateSchema:
    name: str
    bio: str
    member_rows: list

    @classmethod
    def from_post(cls, request) -> "TeamCreateSchema":
        POST   = request.POST
        emails = POST.getlist('member_email')
        roles  = POST.getlist('member_role')
        obj = cls(
            name = POST.get('name', '').strip(),
            bio  = POST.get('bio', '').strip(),
            member_rows = [
                TeamMemberRow(email=e.strip(), role=(r.strip() or 'member'))
                for e, r in zip(emails, roles)
                if e.strip()
            ],
        )
        obj._request = request
        return obj

    def is_valid_name(self) -> bool:
        if not self.name:
            messages.error(self._request, 'Team name is required')
            return False
        return True

    def is_valid_member_rows(self) -> bool:
        from teams.models import TeamMember
        ok = True
        for row in self.member_rows:
            if row.role not in TeamMember.Role.values:
                messages.error(self._request, f'Invalid role for {row.email}')
                ok = False
        return ok

    def is_valid_has_admin(self) -> bool:
        """Empty rows are fine — TeamService always makes the creator an admin.

        When rows are supplied (the create modal), at least one must be Team
        admin so a tampered submit cannot leave the team with only members.
        """
        from teams.models import TeamMember
        if not self.member_rows:
            return True
        if any(row.role == TeamMember.Role.ADMIN for row in self.member_rows):
            return True
        messages.error(self._request, 'A team needs at least one team admin')
        return False

    def is_valid(self) -> bool:
        results = [
            self.is_valid_name(),
            self.is_valid_member_rows(),
            self.is_valid_has_admin(),
        ]
        return all(results)  # Run ALL validators, not short-circuit


@dataclass
class TeamMemberAddSchema:
    user_id: int | None
    role: str

    @classmethod
    def from_post(cls, request) -> "TeamMemberAddSchema":
        POST = request.POST
        raw_id = POST.get('user_id', '').strip()
        obj = cls(
            user_id = int(raw_id) if raw_id.isdigit() else None,
            role    = POST.get('role', 'member').strip(),
        )
        obj._request = request
        return obj

    def is_valid_user_id(self) -> bool:
        if not self.user_id:
            messages.error(self._request, 'Select a member to add')
            return False
        return True

    def is_valid_role(self) -> bool:
        from teams.models import TeamMember
        if self.role not in TeamMember.Role.values:
            messages.error(self._request, 'Invalid role')
            return False
        return True

    def is_valid(self) -> bool:
        results = [
            self.is_valid_user_id(),
            self.is_valid_role(),
        ]
        return all(results)


@dataclass
class TeamMemberRoleSchema:
    role: str

    @classmethod
    def from_post(cls, request) -> 'TeamMemberRoleSchema':
        obj = cls(role=request.POST.get('role', 'member').strip())
        obj._request = request
        return obj

    def is_valid(self) -> bool:
        from teams.models import TeamMember
        if self.role not in TeamMember.Role.values:
            messages.error(self._request, 'Invalid role')
            return False
        return True
