from django.contrib import messages
from django.views import View

from core.mixins import OrgMemberRequiredMixin
from users.schemas import ProfileUpdateSchema
from users.service import ProfileService


def _settings_pane_or_ok(request, section='profile'):
    """After a profile write from Settings, re-render the pane; otherwise OK."""
    from utils.view_helper import htmx
    hx = htmx(request)
    if hx and hx.target == 'settings-pane':
        from settings_ui.panes import render_pane
        return render_pane(request, section)
    from django.http import HttpResponse
    return HttpResponse(status=204)


class ProfileUpdateView(OrgMemberRequiredMixin, View):
    def post(self, request):
        data = ProfileUpdateSchema.from_post(request)
        if not data.is_valid():
            return _settings_pane_or_ok(request, 'profile')
        ProfileService.update_profile(request.user, data)
        messages.success(request, 'Profile updated')
        return _settings_pane_or_ok(request, 'profile')


class ProfileAvatarUploadView(OrgMemberRequiredMixin, View):
    def post(self, request):
        f = request.FILES.get('avatar')
        if not f:
            messages.error(request, 'No file')
            return _settings_pane_or_ok(request, 'profile')
        if f.content_type not in {'image/jpeg', 'image/png', 'image/webp', 'image/gif'}:
            messages.error(request, 'Only JPEG, PNG, WEBP, or GIF allowed')
            return _settings_pane_or_ok(request, 'profile')
        if f.size > 5 * 1024 * 1024:
            messages.error(request, 'Max 5 MB')
            return _settings_pane_or_ok(request, 'profile')
        try:
            ProfileService.set_avatar(request.user, f, request.org.subdomain)
        except Exception as exc:
            messages.error(request, str(exc))
            return _settings_pane_or_ok(request, 'profile')
        messages.success(request, 'Photo updated')
        return _settings_pane_or_ok(request, 'profile')


class ProfileAvatarClearView(OrgMemberRequiredMixin, View):
    def post(self, request):
        ProfileService.clear_avatar(request.user)
        messages.success(request, 'Photo removed')
        return _settings_pane_or_ok(request, 'profile')
