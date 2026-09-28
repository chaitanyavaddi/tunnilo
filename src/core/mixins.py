from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect
from django.conf import settings


def org_scoped_permission_mixin(model, *, lookup_kwarg, attr_name, filter_field='slug',
                                 request_attr=None, queryset=None):
    """Build a LoginRequiredMixin that loads `model` scoped to request.org by
    `lookup_kwarg`/`filter_field`, stores it as self.<attr_name> and
    request.<request_attr or attr_name>, and enforces `permission_required`
    (set by the subclass) against it if given."""
    request_attr = request_attr or attr_name

    class ObjectPermissionRequiredMixin(LoginRequiredMixin):
        login_url = "/login/"
        permission_required = None

        def dispatch(self, request, *args, **kwargs):
            if not request.user.is_authenticated:
                return self.handle_no_permission()
            base = model.objects if queryset is None else queryset
            obj = get_object_or_404(base, org=request.org, **{filter_field: kwargs.get(lookup_kwarg)})
            setattr(self, attr_name, obj)
            setattr(request, request_attr, obj)
            if self.permission_required and not request.user.has_perm(self.permission_required, obj):
                raise PermissionDenied(f'Missing permission: {self.permission_required}')
            return super().dispatch(request, *args, **kwargs)

    ObjectPermissionRequiredMixin.__name__ = f'{model.__name__}PermissionRequiredMixin'
    ObjectPermissionRequiredMixin.__qualname__ = ObjectPermissionRequiredMixin.__name__
    return ObjectPermissionRequiredMixin


class OrgMemberRequiredMixin(LoginRequiredMixin):
    """Requires login + that the user is a member of request.org (set by
    SubdomainMiddleware). Shared base for any org-subdomain view that isn't
    scoped to a specific sub-object (team, agent, ...) — those use their own
    object-scoped permission mixin on top of this."""
    login_url = "/login/"

    def dispatch(self, request, *args, **kwargs):
        main = getattr(settings, "MAIN_DOMAIN", "localhost:8000")
        if not request.user.is_authenticated:
            return redirect(f"http://{main}/login/")
        if not getattr(request, "org", None):
            return redirect(f"http://{main}/console/")
        from orgs.models import OrgMember
        if not OrgMember.objects.filter(user=request.user, org=request.org).exists():
            return redirect(f"http://{main}/console/")
        return super().dispatch(request, *args, **kwargs)


def crumbs(team, *rest, home_icon=False):
    """Breadcrumb rows for a page inside a team.

    Built here rather than inline in the template because cotton's `:attr`
    only evaluates literals — a list containing a context variable is not one,
    and silently renders nothing at all.

    Each `rest` item is a label, or a (label, url) pair. The last crumb is the
    page you are on and never gets a link: a breadcrumb whose final item
    navigates to itself lies about where you are.

    `home_icon` puts a house glyph in front of the team name — the boards
    only draw it on the Home brief itself, not on every other breadcrumb.
    """
    rows = [{'label': team.name if team else 'No team', 'url': '', 'icon': 'home' if home_icon else ''}]
    for item in rest:
        if isinstance(item, (tuple, list)):
            rows.append({'label': item[0], 'url': item[1]})
        else:
            rows.append({'label': item, 'url': ''})
    return rows
