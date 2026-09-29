"""POST shapes for the Integrations screens — same pattern as teams.schemas."""
from dataclasses import dataclass

from django.contrib import messages

from tools.models import Approval, IntegrationTool


def _lane(raw: str) -> str:
    if raw == IntegrationTool.Lane.SHARED:
        return IntegrationTool.Lane.SHARED
    return IntegrationTool.Lane.PERSONAL


@dataclass
class ConnectSchema:
    toolkit: str
    lane: str

    @classmethod
    def from_post(cls, request) -> 'ConnectSchema':
        post = request.POST
        obj = cls(
            toolkit=(post.get('toolkit') or '').strip(),
            lane=_lane(post.get('lane') or post.get('mode') or ''),
        )
        obj._request = request
        return obj

    def is_valid_toolkit(self) -> bool:
        if not self.toolkit:
            messages.error(self._request, 'Pick an app to connect')
            return False
        return True

    def is_valid(self) -> bool:
        return all([self.is_valid_toolkit()])


@dataclass
class ConnectionOptionSchema:
    """Turn Personal or Shared on/off for an app."""
    option: str
    enable: bool

    @classmethod
    def from_post(cls, request) -> 'ConnectionOptionSchema':
        post = request.POST
        if 'personal' in post:
            option, raw = 'personal', post.get('personal', '')
        elif 'shared' in post:
            option, raw = 'shared', post.get('shared', '')
        else:
            option, raw = 'shared', post.get('mode', '')
        obj = cls(
            option='shared' if option == 'shared' else 'personal',
            enable=raw in ('on', '1', 'true', 'shared', 'personal'),
        )
        obj._request = request
        return obj

    def is_valid(self) -> bool:
        return True


# Back-compat name used by ModeView while templates migrate.
SharedToggleSchema = ConnectionOptionSchema


@dataclass
class ToolToggleSchema:
    enabled: bool

    @classmethod
    def from_post(cls, request) -> 'ToolToggleSchema':
        obj = cls(enabled=request.POST.get('enabled') == 'true')
        obj._request = request
        return obj

    def is_valid(self) -> bool:
        return True


@dataclass
class ToolApprovalSchema:
    approval: int

    @classmethod
    def from_post(cls, request) -> 'ToolApprovalSchema':
        raw = request.POST.get('approval', '0')
        try:
            value = int(raw)
        except (TypeError, ValueError):
            value = -1
        obj = cls(approval=value)
        obj._request = request
        return obj

    def is_valid_approval(self) -> bool:
        if self.approval not in Approval.values:
            messages.error(self._request, 'Invalid approval level')
            return False
        return True

    def is_valid(self) -> bool:
        return all([self.is_valid_approval()])


@dataclass
class RequestAccessSchema:
    toolkit: str
    note: str

    @classmethod
    def from_post(cls, request) -> 'RequestAccessSchema':
        post = request.POST
        obj = cls(
            toolkit=(post.get('toolkit') or '').strip(),
            note=(post.get('note') or '').strip(),
        )
        obj._request = request
        return obj

    def is_valid_toolkit(self) -> bool:
        if not self.toolkit:
            messages.error(self._request, 'Pick an app to request')
            return False
        return True

    def is_valid(self) -> bool:
        return all([self.is_valid_toolkit()])


@dataclass
class LaneSelectAllSchema:
    lane: str
    enabled: bool

    @classmethod
    def from_post(cls, request) -> 'LaneSelectAllSchema':
        post = request.POST
        obj = cls(
            lane=_lane(post.get('lane') or ''),
            enabled=post.get('enabled') == 'true',
        )
        obj._request = request
        return obj

    def is_valid(self) -> bool:
        return True
