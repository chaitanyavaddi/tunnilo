import json
import secrets
import urllib.parse
import urllib.request

from django.shortcuts import render, redirect
from django.views import View
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.contrib import messages
from django.conf import settings
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django_cotton.utils import render_component

from users.models import User
from utils.view_helper import htmx, redirect_to

backend = "django.contrib.auth.backends.ModelBackend"

GOOGLE_AUTH_URL  = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_INFO_URL  = "https://www.googleapis.com/oauth2/v3/userinfo"


def _send_welcome_email(user):
    from core.email import send_email_async
    brand_color = getattr(settings, 'BRAND_PRIMARY', '#3730a3')
    html = render_to_string('emails/welcome.html', {'brand_color': brand_color})
    send_email_async(user.email, 'Welcome', html)


def _user_home(user):
    from orgs.models import Organization, OrgMember
    membership = OrgMember.objects.filter(user=user).select_related('org').first()
    if membership is None:
        # Under SINGLE_TENANT_SUBDOMAIN there's no self-service org picker to
        # send an org-less user to (orgs.urls isn't even mounted while this
        # is on — see core.middleware) — every signup just joins the one org.
        single_tenant = getattr(settings, 'SINGLE_TENANT_SUBDOMAIN', None)
        org = Organization.objects.filter(subdomain=single_tenant, is_active=True).first() if single_tenant else None
        if org is not None:
            membership = OrgMember.objects.create(org=org, user=user, role=OrgMember.Role.EDITOR)
    if membership is None:
        return '/console/create/'
    # Under SINGLE_TENANT_SUBDOMAIN the bare domain *is* the workspace (see
    # core.middleware), so /console/ isn't routed there at all — that
    # deployment goes straight in.
    if getattr(settings, 'SINGLE_TENANT_SUBDOMAIN', None):
        return membership.org.absolute_url('/dashboard/')
    # Otherwise the console, not the workspace: someone running several of them
    # starts here, and skipping it for the single-org case would give the
    # product two different front doors depending on how many you have.
    return '/console/'


def _redirect_if_subdomain(request, path):
    """Bounces login/signup/password-reset out to the bare MAIN_DOMAIN when
    they're hit on a real org's subdomain — a User isn't scoped to one org,
    so auth happens on neutral ground, then _user_home() sends them to
    their own org's dashboard afterward.

    Skipped for the single-tenant org specifically: under
    SINGLE_TENANT_SUBDOMAIN its "subdomain" already *is* MAIN_DOMAIN, so
    bouncing to MAIN_DOMAIN would just redirect the request to itself.
    Logging out (or resetting a password) should show that org's own
    login page, not loop.
    """
    org = getattr(request, 'org', None)
    if org and org.subdomain != getattr(settings, 'SINGLE_TENANT_SUBDOMAIN', None):
        main = getattr(settings, 'MAIN_DOMAIN', 'localhost:8000')
        return redirect(f'http://{main}{path}')
    return None


def _auth_ctx(**extra):
    """Context every signed-out page needs.

    `google_enabled` rather than passing the client id to the template: the
    page has no business knowing the id, only whether the button should be
    drawn, and a button that leads to a misconfigured consent screen is worse
    than no button.
    """
    return {'google_enabled': bool(getattr(settings, 'GOOGLE_CLIENT_ID', '')), **extra}


class LoginView(View):

    def get(self, request):
        r = _redirect_if_subdomain(request, '/login/')
        if r: return r
        if request.user.is_authenticated:
            return redirect("orgs:list")
        return render(request, "pages/auth/login.html", _auth_ctx())

    def post(self, request):
        hx       = htmx(request)
        email    = request.POST.get("email", "").strip()
        password = request.POST.get("password", "")

        def fail():
            if hx:
                return HttpResponse(render_component(request, "features.auth.login-form", {"data": request.POST}))
            return render(request, "pages/auth/login.html", _auth_ctx(data=request.POST))

        if not email or not password:
            messages.error(request, "All fields are required")
            return fail()
        user = authenticate(request, username=email, password=password)
        if not user:
            messages.error(request, "Invalid email or password")
            return fail()
        login(request, user, backend=backend)
        return redirect_to(request, _user_home(user))


class SignupView(View):

    def get(self, request):
        r = _redirect_if_subdomain(request, '/signup/')
        if r: return r
        if request.user.is_authenticated:
            return redirect("orgs:list")
        return render(request, "pages/auth/signup.html", _auth_ctx())

    def post(self, request):
        hx        = htmx(request)
        email     = request.POST.get("email", "").strip()
        password  = request.POST.get("password", "")
        password1 = request.POST.get("password1", "")

        def fail():
            if hx:
                return HttpResponse(render_component(request, "features.auth.signup-form", {"data": request.POST}))
            return render(request, "pages/auth/signup.html", _auth_ctx(data=request.POST))

        if not email or not password or not password1:
            messages.error(request, "All fields are required")
            return fail()
        if User.objects.filter(email=email).exists():
            messages.error(request, "Email already registered")
            return fail()
        if password != password1:
            messages.error(request, "Passwords don't match")
            return fail()
        user = User.objects.create_user(email=email, password=password)
        _send_welcome_email(user)
        login(request, user, backend=backend)
        return redirect_to(request, _user_home(user))


class LogoutView(View):

    def get(self, request):
        logout(request)
        main = getattr(settings, "MAIN_DOMAIN", "localhost:8000")
        return redirect(f"http://{main}/")

    def post(self, request):
        logout(request)
        main = getattr(settings, "MAIN_DOMAIN", "localhost:8000")
        return redirect(f"http://{main}/")


class ForgotPasswordView(View):

    def get(self, request):
        r = _redirect_if_subdomain(request, '/forgot-password/')
        if r: return r
        return render(request, 'pages/auth/forgot_password.html')

    def post(self, request):
        email = request.POST.get('email', '').strip()
        if email:
            try:
                user = User.objects.get(email=email)
                token  = PasswordResetTokenGenerator().make_token(user)
                uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
                main = getattr(settings, 'MAIN_DOMAIN', 'localhost:8000')
                reset_url = f'https://{main}/reset-password/{uidb64}/{token}/'
                html = render_to_string('emails/password_reset.html', {
                    'reset_url': reset_url,
                    'brand_color': getattr(settings, 'BRAND_PRIMARY', '#3730a3'),
                })
                from core.email import send_email_async
                send_email_async(user.email, 'Reset your password', html)
            except User.DoesNotExist:
                pass
        return render(request, 'pages/auth/forgot_password.html', {'sent': True})


class ResetPasswordConfirmView(View):

    def _get_user(self, uidb64):
        try:
            uid = force_str(urlsafe_base64_decode(uidb64))
            return User.objects.get(pk=uid)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return None

    def get(self, request, uidb64, token):
        r = _redirect_if_subdomain(request, f'/reset-password/{uidb64}/{token}/')
        if r: return r
        user  = self._get_user(uidb64)
        valid = user is not None and PasswordResetTokenGenerator().check_token(user, token)
        return render(request, 'pages/auth/reset_password_confirm.html', {
            'valid': valid, 'uidb64': uidb64, 'token': token,
        })

    def post(self, request, uidb64, token):
        user = self._get_user(uidb64)
        if not user or not PasswordResetTokenGenerator().check_token(user, token):
            return render(request, 'pages/auth/reset_password_confirm.html', {'valid': False})

        password  = request.POST.get('password', '')
        password1 = request.POST.get('password1', '')
        ctx = {'valid': True, 'uidb64': uidb64, 'token': token}

        if not password or not password1:
            messages.error(request, 'Both fields are required')
            return render(request, 'pages/auth/reset_password_confirm.html', ctx)
        if password != password1:
            messages.error(request, "Passwords don't match")
            return render(request, 'pages/auth/reset_password_confirm.html', ctx)

        user.set_password(password)
        user.save()
        login(request, user, backend=backend)
        return redirect_to(request, _user_home(user))


def _google_callback_url(request):
    scheme = 'https' if not settings.DEBUG else 'http'
    main = getattr(settings, 'MAIN_DOMAIN', 'localhost:8000')
    return f'{scheme}://{main}/auth/google/callback/'


def google_login(request):
    state = secrets.token_urlsafe(16)
    request.session['google_oauth_state'] = state
    params = {
        'client_id':     settings.GOOGLE_CLIENT_ID,
        'redirect_uri':  _google_callback_url(request),
        'response_type': 'code',
        'scope':         'openid email profile',
        'state':         state,
        'access_type':   'online',
    }
    return redirect(GOOGLE_AUTH_URL + '?' + urllib.parse.urlencode(params))


def google_callback(request):
    error = request.GET.get('error')
    if error:
        messages.error(request, 'Google sign-in was cancelled.')
        return redirect('auth_login')

    state_in    = request.GET.get('state', '')
    state_saved = request.session.pop('google_oauth_state', '')
    if not state_saved or state_in != state_saved:
        messages.error(request, 'Invalid state. Please try again.')
        return redirect('auth_login')

    code = request.GET.get('code', '')
    if not code:
        messages.error(request, 'No code returned by Google.')
        return redirect('auth_login')

    token_data = urllib.parse.urlencode({
        'code':          code,
        'client_id':     settings.GOOGLE_CLIENT_ID,
        'client_secret': settings.GOOGLE_CLIENT_SECRET,
        'redirect_uri':  _google_callback_url(request),
        'grant_type':    'authorization_code',
    }).encode()
    try:
        req = urllib.request.Request(GOOGLE_TOKEN_URL, data=token_data, method='POST')
        with urllib.request.urlopen(req, timeout=10) as resp:
            token_json = json.loads(resp.read())
        access_token = token_json.get('access_token', '')
        info_req = urllib.request.Request(
            GOOGLE_INFO_URL,
            headers={'Authorization': f'Bearer {access_token}'},
        )
        with urllib.request.urlopen(info_req, timeout=10) as resp:
            info = json.loads(resp.read())
    except Exception:
        messages.error(request, 'Could not connect to Google. Please try again.')
        return redirect('auth_login')

    email = info.get('email', '').lower().strip()
    if not email:
        messages.error(request, 'Google did not return an email address.')
        return redirect('auth_login')

    user, created = User.objects.get_or_create(
        email=email,
        defaults={'name': info.get('name', '')},
    )
    if created:
        _send_welcome_email(user)
    login(request, user, backend=backend)
    return redirect(_user_home(user))
