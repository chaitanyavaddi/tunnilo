import logging
import os

from ._env import BASE_DIR, env, env_bool, env_flag, env_int, env_optional

# LLM providers are configured by env var too — litellm, which crewai uses
# underneath, reads OPENAI_API_KEY & friends straight off os.environ. dev.py /
# prod.py load the right .env file (.env.dev / .env.prod) before importing
# this module, so by the time the env() calls below run, os.environ is
# already populated. Never commit an .env file; never inline a key.

SECRET_KEY = env("SECRET_KEY")

INSTALLED_APPS = [
    "django_cotton",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.humanize",
    "django.contrib.staticfiles",
    "rules.apps.AutodiscoverRulesConfig",
    "django_q",
    # Cross-cutting utilities (middleware, templatetags, svg icons) were
    # already imported by path; installing the app is what makes its
    # management commands discoverable. It has no models, so nothing migrates.
    "core",
    "events",
    "users",
    "settings_ui",
    "website",
    "marketing",
    "authentication",
    "dashboard",
    "orgs",
    "teams",
    "tools",
    "integrations",
    "skills",
    "knowledge",
    "agents",
    "channels",
    "tasks",
    "routines",
    "flows",
    "chats",
    "provisioning",
    "orchestration",
    "ops",
]

AUTHENTICATION_BACKENDS = [
    "rules.permissions.ObjectPermissionBackend",
    "django.contrib.auth.backends.ModelBackend",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "core.middleware.CacheableResponseMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.SubdomainMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# django-q2's ORM broker: enqueued tasks (see tasks.tasks.route_task) are
# rows in this same database, not held in this process's memory — a crash or
# redeploy between enqueue and execution leaves the row for the next worker
# instead of silently dropping it. No Redis/RabbitMQ needed, but a worker
# process actually has to be running for anything to happen:
#   python manage.py qcluster
# `sync` is overridden to True in tests (see tasks.tests) so async_task()
# runs inline instead of needing a cluster.
# Each worker is a process that loads Django and, the moment it runs a flow,
# CrewAI's whole tree — so this is a memory setting far more than a throughput
# one. Four of them alongside gunicorn is most of a 4GB host, which leaves a
# docker build on the same box nothing to work with.
#
# A plain os.environ read with a default rather than env_int(), so it can be
# turned down on a deployment that is short of memory without every .env file
# gaining a key first — the same reasoning SINGLE_TENANT_SUBDOMAIN carries.
# max_rss is the reason worker memory ever comes back down. A worker that has
# once run a flow has imported CrewAI's whole tree — chromadb, tokenizers,
# onnxruntime — and holds it for the life of the process. With `recycle` at
# 500 tasks and no size cap, a quiet deployment reaches its high-water mark in
# a handful of requests and simply stays there, which reads as a leak and is
# really just a process that is never asked to leave.
#
# Kilobytes, and a peak rather than a current reading: django_q.worker checks
# resource.getrusage().ru_maxrss after each task, so a worker finishes what it
# is doing and then exits to be replaced. Nothing is interrupted.
Q_CLUSTER = {
    "name": "tunnel",
    "orm": "default",
    "workers": int(os.environ.get("Q_WORKERS", "4")),
    "max_rss": int(os.environ.get("Q_MAX_RSS_MB", "500")) * 1024,
    # Per-service, because the two clusters want opposite things: chat replies
    # should fail fast, a routine step may legitimately run for minutes.
    # `retry` must stay above `timeout` — it is how long an unacknowledged job
    # waits before the broker hands it to another worker, and a job still
    # running when that fires would be run twice.
    "timeout": int(os.environ.get("Q_TIMEOUT", "90")),
    "retry": int(os.environ.get("Q_RETRY", "120")),
    "queue_limit": 50,
    "bulk": 10,
    # django-q2 pops this when Q_CLUSTER_NAME names a different cluster and
    # raises KeyError if it is missing, which would stop the background worker
    # from starting at all. Empty: per-cluster tuning comes from the Q_* env
    # vars the compose file sets, not from here.
    "ALT_CLUSTERS": {},
}
# Which queue this cluster drains is `Q_CLUSTER_NAME` in the environment (a
# django-q convention — no code reads it). Unset, it drains the default,
# interactive queue; the background worker sets it to core.queues.BACKGROUND.
# Both keep `name` above, which only salts the signed payloads and so must
# match across clusters.

ROOT_URLCONF = "tunnel.urls"

# Every app lives under src/, which is on sys.path but is not the directory
# manage.py runs from — so a bare `manage.py test` discovered nothing at all
# and quietly reported success. Pointing the runner at src/ is what makes
# "did I break anything" a question one command answers.
TEST_RUNNER = "core.testing.SrcTestRunner"

TEMPLATES = [
    {
        # Django's native engine, wrapped by django_cotton (see INSTALLED_APPS)
        # to add its component loader. One root templates/ folder for pages;
        # components live under templates/cotton/ — the ecosystem-standard
        # COTTON_DIR convention — split into primitives/ (one HTML element,
        # with variants) and components/ (a screen's parts, composed from
        # primitives). See docs/04_frontend_refactor.md.
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.brand",
                "core.context_processors.current_team",
                "core.context_processors.sidebar",
            ],
            "builtins": ["django.templatetags.static", "core.templatetags.ui"],
        },
    },
]

WSGI_APPLICATION = "tunnel.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"

STATICFILES_DIRS = [
    BASE_DIR / "static",
]
STATIC_ROOT = BASE_DIR / "staticfiles"

# What people upload into a skill. On disk, on this box, deliberately — see
# core.media for the tradeoff that buys and what it costs.
#
# Overridable because the default is wrong the moment this runs in a
# container: BASE_DIR is inside the image, so uploads would live in a layer
# that the next deploy throws away. Point MEDIA_ROOT at a mounted volume
# there (docker-compose.yml does).
#
# A plain os.environ read for the same reason SINGLE_TENANT_SUBDOMAIN is one:
# the default is right for every existing deployment, so nobody has to add a
# line to a .env file to keep working.
MEDIA_URL = "/media/"
MEDIA_ROOT = os.environ.get("MEDIA_ROOT", "").strip() or (BASE_DIR / "media")

# The task composer's file attachments (tasks.models.TaskAttachment). What
# happens with an attached file is a later phase's problem — this is only the
# cap the upload endpoint enforces, kept as one settings line so it can be
# turned down for a memory-constrained deploy without touching a view.
TASK_ATTACHMENT_MAX_BYTES = int(os.environ.get("TASK_ATTACHMENT_MAX_BYTES", "") or 100 * 1024 * 1024)

# Composio (tools.composio_service). The key lives in the environment, never
# here — see .env.dev. The toolkit list is what's actually enabled in the
# Composio dashboard for this project; a toolkit not in this list has no
# catalogue entry to connect from, same shape as ToolService's BUILTIN
# catalogue.
COMPOSIO_API_KEY = os.environ.get("COMPOSIO_API_KEY", "").strip()
COMPOSIO_TOOLKITS = ["gmail", "slack", "github"]

AUTH_USER_MODEL = "users.User"
LOGIN_URL = "/login/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Only one logger is configured, and only so it is not silently dropped:
# Python discards INFO records from a logger with no handler. `marketing.leads`
# is every address typed into the home page's "See Tunnilo" box, written to
# stdout so the deploy's log collector keeps it until the follow-up
# automation exists. Everything else keeps Django's default logging.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "marketing.leads": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

MAIN_DOMAIN = "localhost:8000"

# Set (in .env.prod, not here) to one Organization's `subdomain` value to
# make the bare MAIN_DOMAIN itself resolve to that org — no <org>. prefix,
# so every visitor is just "in" that one org. This is what lets the whole
# platform live at a single hostname (tunnel.certa.dev) that fits under the
# free Universal SSL wildcard, instead of needing Advanced Certificate
# Manager/Custom Hostnames for <org>.tunnel.certa.dev.
#
# Deliberately a plain os.environ read, not env_optional(): nothing else
# about multi-tenancy changes when this is unset (every .env file everywhere
# keeps working with zero edits), and going back to true multi-tenant later
# is just unsetting this one var — SubdomainMiddleware's real per-subdomain
# resolution (see core.middleware) is untouched either way.
SINGLE_TENANT_SUBDOMAIN = os.environ.get("SINGLE_TENANT_SUBDOMAIN", "").strip().lower() or None

GOOGLE_CLIENT_ID     = env("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET")

# ── CrewAI telemetry: off ────────────────────────────────────────────
# Two reasons, and the second is a real bug, not a preference:
#
#  1. This is a self-hosted internal platform — agent goals, task text and
#     outputs shouldn't be shipped to a third party by default.
#  2. crewai's telemetry installs process-wide SIGTERM/SIGINT/SIGHUP/SIGTSTP
#     handlers (crewai/telemetry/telemetry.py::_register_shutdown_handlers)
#     that tear down its OpenTelemetry BatchSpanProcessor. Inside a Django
#     server those signals mean "reload" or "job control", not "exit" — and
#     once that processor is down, later runs die with
#     "RuntimeError: cannot schedule new futures after shutdown".
#     A library embedded in a web app has no business grabbing signals.
#
# Set here rather than in .env so it can't be forgotten, and before crewai is
# ever imported — it reads these at import time.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

# ── Chat context ─────────────────────────────────────────────────────
# Agent runs are stateless, so every turn re-sends the conversation. Left
# unbounded that means a bill growing with the square of the conversation, so
# history is budgeted by (estimated) tokens and anything over the budget is
# folded into a running summary rather than dropped.
#
# This is a cost control, not a capacity one — the models we target have far
# larger context windows than this.
CHAT_CONTEXT_TOKEN_BUDGET = env_int("CHAT_CONTEXT_TOKEN_BUDGET")

# Model used to write those summaries. Blank in the env file = reuse the
# agent's own model, which needs no extra credential; point it at something
# cheap if summarising on a premium model bothers you.
CHAT_SUMMARY_MODEL = env_optional("CHAT_SUMMARY_MODEL")

# ── Agent LLMs ───────────────────────────────────────────────────────
# What a newly created agent runs on. Point this at whichever provider you
# actually hold a key for — otherwise every new agent starts unrunnable.
DEFAULT_LLM_MODEL = env("DEFAULT_LLM_MODEL")

# Offered in the agent inspector's Model dropdown. "provider/model" — the
# prefix is how crewai picks its client and which credential it looks for.
# Extend freely; the agent's stored value is always kept as an option even
# if it isn't listed here.
LLM_MODEL_CHOICES = [
    ("gemini/gemini-2.5-flash",   "Gemini 2.5 Flash"),
    ("gemini/gemini-2.5-pro",     "Gemini 2.5 Pro"),
    ("gemini/gemini-2.0-flash",   "Gemini 2.0 Flash"),
    ("openai/gpt-4o",             "GPT-4o"),
    ("openai/gpt-4o-mini",        "GPT-4o mini"),
    ("anthropic/claude-sonnet-4-5-20250929", "Claude Sonnet 4.5"),
    ("ollama/llama3",             "Llama 3 (local, via Ollama)"),
]

# ── Agent tools ──────────────────────────────────────────────────────
# Folders the file tools may read, as {name: absolute path}. Empty by default,
# which leaves those tools inert.
#
# This mapping is deliberately NOT something a Tool row can override. A Tool's
# config may only name a key from here, because the agent chooses the path it
# reads and the agent's input comes from whoever is chatting with it — a
# user-settable root would be arbitrary file read on this server, reaching
# .env and db.sqlite3. Point these at content directories, never at the
# project root.
#
#   AGENT_FILE_TOOL_ROOTS = {"handbook": "/srv/tunnel/handbook"}
# Dev example: the project's own docs folder, so the file tools are testable
# out of the box. Each value must be a DIRECTORY that exists — a path to a
# single file resolves to nothing and the tool is dropped. Point this at real
# content folders in production, never at the project root.
AGENT_FILE_TOOL_ROOTS = {"docs": str(BASE_DIR / "docs")}

# Whether the catalogue may offer tools that do more than read — writing
# files, uploading to S3, generating images, running code in a sandbox.
#
# Off by default because enabling a capability is org-wide: every team's
# agents get it, and the agent decides when to use it. A read-only mistake
# wastes tokens; a write-or-execute mistake changes something. Turning this on
# is a decision about blast radius, so it shouldn't be inherited.
AGENT_TOOLS_ALLOW_WRITES = env_bool("AGENT_TOOLS_ALLOW_WRITES")

# ── Agent memory ─────────────────────────────────────────────────────
# Cross-conversation memory, scoped per (org, agent, user) — see
# src/engine/memory.py for why per-user and not per-agent. Two switches must
# both be on: this one, and the agent's own `memory_enabled`.
#
# Off by default. Measured: recall adds ~0.7s to every turn, and a write costs
# ~5–7s whenever conversation history is folded. That should be a deliberate
# choice, not something a deployment inherits.
AGENT_MEMORY_ENABLED = env_bool("AGENT_MEMORY_ENABLED")

# How many memories to pull into a turn.
AGENT_MEMORY_RECALL_LIMIT = env_int("AGENT_MEMORY_RECALL_LIMIT")

# Memory's own LLM, used for consolidation decisions and deep-recall analysis.
# CrewAI defaults this to gpt-4o-mini, which needs an OpenAI key — so blank in
# the env file falls back to whatever this deployment already runs agents on.
AGENT_MEMORY_LLM = env_optional("AGENT_MEMORY_LLM") or DEFAULT_LLM_MODEL

# Embedder. None = Gemini via the modern google-genai SDK when a Google key is
# present, else CrewAI's OpenAI default. Set to a provider config dict
# (e.g. {"provider": "ollama", "config": {"model_name": "mxbai-embed-large"}})
# to use anything in CrewAI's provider table.
#
# Note CrewAI's own "google-generativeai" provider needs Google's *deprecated*
# package of that name; engine/adapters/crewai_memory.py passes a callable
# built on the modern SDK instead, so no extra dependency is needed.
AGENT_MEMORY_EMBEDDER = None

# Storage. None = LanceDB on local disk under $CREWAI_STORAGE_DIR/memory.
# Correct for one machine, WRONG for multiple containers — the files aren't
# shared, so each instance would build its own memory and a redeploy would
# lose it. For multi-pod, set this to a CrewAI StorageBackend instance; a
# Qdrant backend ships in crewai.memory.storage.qdrant_edge_storage.
AGENT_MEMORY_STORAGE = None

DATA_UPLOAD_MAX_MEMORY_SIZE = 209715200   # 200 MB — covers large video uploads
FILE_UPLOAD_MAX_MEMORY_SIZE = 10485760    # 10 MB — files above this go to temp disk

# ── Bunny.net storage ─────────────────────────────────────────────
BUNNY_STORAGE_ENDPOINT = env("BUNNY_STORAGE_ENDPOINT")
BUNNY_STORAGE_ZONE     = env("BUNNY_STORAGE_ZONE")
BUNNY_ACCESS_KEY       = env("BUNNY_ACCESS_KEY")
BUNNY_CDN_BASE         = env("BUNNY_CDN_BASE")

# ── Cloudflare R2 (private files) ─────────────────────────────────
# Plain environ reads rather than env(): a deployment without the keys still
# boots and falls back to Bunny, and the docker build needs no placeholders.
R2_ACCOUNT_ID        = os.environ.get("CLOUDFLARE_R2_ACCOUNT_ID", "").strip()
R2_ACCESS_KEY_ID     = os.environ.get("CLOUDFLARE_R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.environ.get("CLOUDFLARE_R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET            = os.environ.get("CLOUDFLARE_R2_BUCKET", "").strip()
# "eu" or "fedramp" when the bucket was created in that jurisdiction — its
# endpoint differs, and the default one answers AccessDenied, not "wrong place".
R2_JURISDICTION      = os.environ.get("CLOUDFLARE_R2_JURISDICTION", "").strip().lower()

# ── Brand colours ────────────────────────────────────────────────────
# The seven themeable tokens, defaulting to the plum palette in
# static/css/tokens.css. These are the ONLY colours an organization will ever
# be able to change; everything else in tokens.css is fixed.
#
# What is deliberately not here: ivory (#FFFFF3) and amber (#9A6B12). Those
# are not brand colours — ivory means "Tunnilo proposes, you decide" and amber
# means "something is wrong", and a tenant that recoloured either would break
# the one thing those tints are for. Same for the neutrals and the status
# colours. See docs/design/DECISIONS.md section 9.
#
# Org settings is not built yet. When it is, it writes these seven and nothing
# more: tokens.css already reads each through a var() with the token as
# fallback, so there is no CSS to change when that lands.
BRAND_FRAME             = "#4E2A47"   # the plum frame the whole app sits in
BRAND_ON_FRAME          = "#E8DAE3"   # rail icons and labels on that frame
BRAND_PRIMARY           = "#6D3B60"   # actions: the one filled button, active nav
BRAND_PRIMARY_HOVER     = "#532B49"
BRAND_ACCENT            = "#9C5A87"   # workspace tile, badges, the agent mark
BRAND_ACCENT_SOFT       = "#F3E6EF"   # "where you are": selection, active rows
BRAND_ACCENT_SOFT_BORDER = "#EBDCE6"

# The ordered list the brand context processor and the org settings form both
# read, so neither can drift from the other.
BRAND_TOKENS = (
    ("frame",             "BRAND_FRAME"),
    ("on-frame",          "BRAND_ON_FRAME"),
    ("primary",           "BRAND_PRIMARY"),
    ("primary-hover",     "BRAND_PRIMARY_HOVER"),
    ("accent",            "BRAND_ACCENT"),
    ("accent-soft",       "BRAND_ACCENT_SOFT"),
    ("accent-soft-border", "BRAND_ACCENT_SOFT_BORDER"),
)

# ── Brand fonts ──────────────────────────────────────────────────────
# Paste any Google Fonts (or other) URL here — it will be loaded in every page.
# BRAND_FONT_FAMILY must match the font-family name(s) in that URL.
BRAND_FONT_URL    = "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"
BRAND_FONT_FAMILY = "Inter, system-ui, -apple-system, 'Segoe UI', sans-serif"

# ── Feature flags ────────────────────────────────────────────────────
# The keep-current loop (DECISIONS section 12): Tunnilo drafts operation
# updates from real work and the owner approves them. The models and the
# review flow are built; the entry points stay hidden until this is on.
FEATURES = {
    "keep_current_loop": False,
}

CLOUDFLARE_API_TOKEN = env("CLOUDFLARE_API_TOKEN")
CLOUDFLARE_ZONE_ID   = env("CLOUDFLARE_ZONE_ID")

RESEND_API_KEY      = env("RESEND_API_KEY")
EMAIL_FROM_NOREPLY  = env("EMAIL_FROM_NOREPLY")
EMAIL_FROM_UPDATES  = env("EMAIL_FROM_UPDATES")

# Whether outbound mail actually leaves. Off is not the same as an unset key:
# a wrong key logs a failure per signup and per password reset, which is noise
# that hides real errors, and the sending itself is best-effort anyway (see
# core.email) so nothing downstream notices either way.
#
# env_flag, not env_bool: a required key would stop every existing .env file
# and the deployed environment from booting until it was added.
EMAIL_ENABLED = env_flag("EMAIL_ENABLED", default=True)

# Whether a request from a connected platform has to come from somebody we can
# place — a member of a team in this org, matched by the email on their
# platform profile.
#
# On is the right setting: a shared Slack channel can hold anyone, and work
# opened for a stranger both spends this org's budget and lands with no team
# to route through. Off exists for the window before a workspace has granted
# the scope that returns an email at all (`users:read.email`), where every
# sender looks like a stranger and requiring one would turn everybody away.
REQUIRE_KNOWN_SENDER = env_flag("REQUIRE_KNOWN_SENDER", default=True)

RESERVED_SUBDOMAINS = [
    "console", "dashboard", "billing", "contact", "me", "api", "admin", "ops",
    "login", "logout", "signup", "register", "auth", "oauth",
    "account", "accounts", "profile", "settings", "config",
    "www", "mail", "email", "smtp", "pop", "imap", "ftp", "sftp",
    "ssh", "vpn", "cdn", "static", "assets", "media", "files",
    "ns", "ns1", "ns2", "dns", "mx", "ssl", "secure",
    "help", "support", "docs", "documentation", "status", "health",
    "news", "about", "jobs", "careers", "legal", "privacy",
    "terms", "press", "partners", "developers", "dev",
    "localhost", "test", "staging", "prod", "production", "demo",
    "beta", "alpha", "internal", "intranet", "portal",
]

# logo.dev publishable key for the marketing page's customer logos. Publishable
# keys are meant to ship in page HTML, so a hardcoded default is fine.
LOGO_DEV_TOKEN = os.environ.get("LOGO_DEV_TOKEN", "pk_XKPZo2S8Qz65ZOQMPS0MwA")
