from django.shortcuts import render, redirect
from django.views import View
from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.http import HttpResponse
from django_cotton.utils import render_component

from orgs.models import Organization, OrgMember
from orgs.service import WINDOW_DAYS, OrgService
from utils.view_helper import htmx, redirect_to

TEMPLATE_CONSOLE = 'pages/console/console.html'
TEMPLATE_CREATE  = 'pages/orgs/org_create.html'


def _org_dashboard_url(org):
    return org.absolute_url('/dashboard/')


class OrgConsoleView(LoginRequiredMixin, View):
    """/console/ — every workspace you belong to, as cards.

    Where signing in lands, even with one workspace: this is the screen an
    agency running several of them starts from, and skipping it for the
    single-org case would mean the product has two different front doors
    depending on how many clients you happen to have.
    """
    login_url = "/login/"

    def get(self, request):
        orgs = OrgService.for_user(request.user)
        return render(request, TEMPLATE_CONSOLE, {
            'orgs': orgs,
            'window_days': WINDOW_DAYS,
        })


class OrgCreateView(LoginRequiredMixin, View):
    login_url = "/login/"

    def get(self, request):
        return render(request, TEMPLATE_CREATE)

    def post(self, request):
        hx        = htmx(request)
        name      = request.POST.get("name", "").strip()
        subdomain = request.POST.get("subdomain", "").lower().strip()

        def fail():
            if hx:
                return HttpResponse(render_component(request, "components.orgs.org-create-form", {"data": request.POST}))
            return render(request, TEMPLATE_CREATE, {"data": request.POST})

        if not name or not subdomain:
            messages.error(request, "Organization name and subdomain are required")
            return fail()
        if subdomain in settings.RESERVED_SUBDOMAINS:
            messages.error(request, "That subdomain is reserved")
            return fail()
        if Organization.objects.filter(subdomain=subdomain).exists():
            messages.error(request, "Subdomain already taken")
            return fail()

        org = Organization.objects.create(
            name=name, subdomain=subdomain,
            brand_primary=getattr(settings, 'BRAND_PRIMARY', '#a03e10'),
            brand_soft=getattr(settings, 'BRAND_SOFT', '#c58e7c'),
        )
        OrgMember.objects.create(org=org, user=request.user, role=OrgMember.Role.OWNER)
        return redirect_to(request, _org_dashboard_url(org))
