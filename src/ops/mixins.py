from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


class StaffRequiredMixin(LoginRequiredMixin):
    """Platform operators only — cross-org visibility is not a tenant feature.

    Staff (or superuser) on the main domain. Org admins stay in their workspace;
    this surface is Tunnilo's own control room.
    """

    login_url = '/login/'

    def dispatch(self, request, *args, **kwargs):
        main = getattr(settings, 'MAIN_DOMAIN', 'localhost:8000')
        if not request.user.is_authenticated:
            return redirect(f'http://{main}/login/?next=/ops/')
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied('Ops is for platform staff only.')
        return super().dispatch(request, *args, **kwargs)
