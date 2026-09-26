"""Serving what people uploaded.

Django's own static server, which its docs tell you not to use in production —
and the warning is about throughput, not correctness. This deployment is one
container behind one proxy, serving a handful of images inside an internal
tool; the alternative is a second piece of infrastructure to configure and
keep in step for no benefit anyone here would feel.

Included from both urlconfs for the same reason /admin/ is: whichever one a
deployment routes through, an <img src="/media/…"> in a skill has to resolve.

If this ever fronts real traffic, delete this file and let the proxy serve
MEDIA_ROOT directly at the same prefix. Nothing else changes: the URLs the
editor writes are already just paths.
"""
from django.conf import settings
from django.urls import re_path
from django.views.static import serve

urlpatterns = [
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]
