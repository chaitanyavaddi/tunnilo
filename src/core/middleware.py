from django.conf import settings
from orgs.models import Organization


class CacheableResponseMiddleware:
    """Strip Set-Cookie and Vary: Cookie from publicly cacheable responses."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if 's-maxage' in response.get('Cache-Control', ''):
            if 'csrftoken' in response.cookies:
                del response.cookies['csrftoken']
            vary = response.get('Vary', '')
            stripped = ', '.join(v.strip() for v in vary.split(',') if v.strip().lower() != 'cookie')
            if stripped:
                response['Vary'] = stripped
            elif vary:
                del response['Vary']
        return response


class DevStaticNoCacheMiddleware:
    """
    Dev-only. static/css/output.css and carbon.css have stable filenames
    (no content hash) and Django's/WhiteNoise's dev-mode responses carry no
    explicit Cache-Control — browsers then apply HEURISTIC caching off
    Last-Modified alone, which reuses a stale CSS build across page loads
    within the same session and looks exactly like a broken template/style,
    not a cache issue. Forcing revalidation on every request avoids that
    false signal while iterating locally. Production serves hashed
    filenames via ManifestStaticFilesStorage (see settings/prod.py), where
    aggressive caching is correct and safe, so this never runs there.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(settings.STATIC_URL):
            response['Cache-Control'] = 'no-cache'
        return response


class SubdomainMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        host = request.get_host().split(':')[0].lower()
        main_domain = getattr(settings, 'MAIN_DOMAIN', 'localhost').split(':')[0].lower()
        request.org    = None
        request.domain = getattr(settings, 'MAIN_DOMAIN', 'localhost:8000')

        if host.endswith(f'.{main_domain}'):
            subdomain = host[: -(len(main_domain) + 1)]
            if subdomain and subdomain not in settings.RESERVED_SUBDOMAINS:
                try:
                    request.org     = Organization.objects.get(subdomain=subdomain, is_active=True)
                    request.urlconf = 'tunnel.urls_org'
                except Organization.DoesNotExist:
                    from django.http import HttpResponseRedirect
                    main = getattr(settings, 'MAIN_DOMAIN', 'tunnel.certa.dev')
                    return HttpResponseRedirect(f'https://{main}/')

        # SINGLE_TENANT_SUBDOMAIN: the bare host (no <org>. prefix at all)
        # resolves the same way a real subdomain would, just against a fixed
        # value instead of one parsed from the Host header. See its own
        # comment in settings for why this exists.
        elif host == main_domain and settings.SINGLE_TENANT_SUBDOMAIN:
            org = Organization.objects.filter(
                subdomain=settings.SINGLE_TENANT_SUBDOMAIN, is_active=True,
            ).first()
            if org is not None:
                request.org     = org
                request.urlconf = 'tunnel.urls_org'

        return self.get_response(request)
