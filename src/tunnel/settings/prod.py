from ._env import load_env_file

load_env_file(".env.prod")

from ._env import env, env_flag, env_list
from .base import *

DEBUG = False

# Off until RESEND_API_KEY is a real key. An invalid one does not stop a
# signup — sending is best-effort — it just logs a failure per attempt, and a
# log full of expected failures is where an unexpected one goes unnoticed.
#
# Still reads the environment, so turning it back on is EMAIL_ENABLED=true in
# the deployment's own config rather than an edit here and a redeploy. Only
# the default differs from base.
EMAIL_ENABLED = env_flag("EMAIL_ENABLED", default=False)

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS")

MAIN_DOMAIN = env("MAIN_DOMAIN")

# Cookies scoped to root domain so subdomain sessions work
SESSION_COOKIE_DOMAIN = env("SESSION_COOKIE_DOMAIN")
CSRF_COOKIE_DOMAIN    = env("CSRF_COOKIE_DOMAIN")
CSRF_TRUSTED_ORIGINS  = env_list("CSRF_TRUSTED_ORIGINS")

# HTTPS
SECURE_PROXY_SSL_HEADER      = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT           = True
SESSION_COOKIE_SECURE         = True
CSRF_COOKIE_SECURE            = True
SECURE_HSTS_SECONDS           = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD           = True

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME"),
        "USER": env("DB_USER"),
        "PASSWORD": env("DB_PASSWORD"),
        "HOST": env("DB_HOST"),
        "PORT": env("DB_PORT"),
        "OPTIONS": {
            "sslmode": env("DB_SSLMODE"),
        },
        "CONN_MAX_AGE": 600,
        "CONN_HEALTH_CHECKS": True,
    }
}

# Static files served by WhiteNoise
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
