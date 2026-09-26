from ._env import load_env_file

load_env_file(".env.dev")

from .base import *

DEBUG = True
ALLOWED_HOSTS = ["*"]

# runserver's built-in static-file auto-serving intercepts /static/*
# BEFORE the middleware stack runs at all, so neither WhiteNoise nor our
# own middleware ever sees those requests. whitenoise.runserver_nostatic
# (must be listed before django.contrib.staticfiles) disables that
# shortcut so /static/ actually flows through MIDDLEWARE like it does
# in production.
INSTALLED_APPS = ["whitenoise.runserver_nostatic"] + INSTALLED_APPS

# Force revalidation of /static/ responses in dev — output.css/carbon.css
# have stable filenames (no content hash), and without this browsers apply
# heuristic caching off Last-Modified alone, silently reusing a stale CSS
# build across page loads. See core.middleware.DevStaticNoCacheMiddleware.
MIDDLEWARE = ["core.middleware.DevStaticNoCacheMiddleware"] + MIDDLEWARE

MAIN_DOMAIN = "lvh.me:8000"
SESSION_COOKIE_DOMAIN = ".lvh.me"
CSRF_COOKIE_DOMAIN = ".lvh.me"
CSRF_TRUSTED_ORIGINS = [
    "http://*.lvh.me:8000",
    "http://lvh.me:8000",
]
