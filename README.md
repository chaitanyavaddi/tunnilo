# Tunnilo

Tunnilo is an agentic platform where **people own their agents and the org owns governance**.
Each person turns their day-to-day work into *operations* their agent runs, across 1,500+
integrations. Work arrives in Slack, the right agent picks it up, and anything sensitive waits
for a person's approval.

This repo holds the whole product: the marketing site, the signed-in app, the Slack
integration, and the background workers that run agents.

---

## Quick start (local)

**Prerequisites:** Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 18+ (for Tailwind).

```bash
# 1. Install dependencies
uv sync
npm install

# 2. Configure the environment
cp .env.example .env.dev        # then fill in the values you need

# 3. Build CSS, set up the database, load demo data
npm run build:css
uv run python manage.py migrate
uv run python manage.py seed_demo

# 4. Run the app (two terminals)
uv run python manage.py runserver      # web
uv run python manage.py qcluster       # background worker: runs agents and routines
```

Open **http://lvh.me:8000/**. `lvh.me` resolves to `127.0.0.1` and supports subdomains, which
the app needs because each organisation lives on its own subdomain.

Demo login (from `seed_demo`): `demo1@gmail.com` / `demo1@gmail.com`, then open
**http://meridian.lvh.me:8000/**.

While editing templates or CSS, keep Tailwind rebuilding in a third terminal:

```bash
npm run watch:css
```

---

## Environment

Settings load `.env.dev` locally (`tunnel.settings.dev`) and `.env.prod` in production
(`tunnel.settings.prod`). `.env.example` lists every key. Env files are gitignored; never commit
real values.

| Area | Keys |
|---|---|
| Core | `SECRET_KEY`, `MAIN_DOMAIN`, `SESSION_COOKIE_DOMAIN`, `CSRF_COOKIE_DOMAIN`, `SINGLE_TENANT_SUBDOMAIN` |
| Database (production) | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_SSLMODE` (local dev always uses `db.sqlite3`) |
| AI and tools | `DEFAULT_LLM_MODEL`, `COMPOSIO_API_KEY` |
| Auth | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (Google sign-in shows only when set) |
| Email | `EMAIL_ENABLED`, `RESEND_API_KEY`, `EMAIL_FROM_NOREPLY`, `EMAIL_FROM_UPDATES` |
| Storage | `MEDIA_ROOT`, `CLOUDFLARE_R2_*`, `BUNNY_*` |
| DNS | `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ZONE_ID` |
| Workers | `Q_WORKERS`, `Q_TIMEOUT`, `Q_RETRY`, `Q_MAX_RSS_MB` |
| Slack | `REQUIRE_KNOWN_SENDER` (see [docs/deploy.md](docs/deploy.md#slack)) |
| Marketing | `LOGO_DEV_TOKEN` (logo.dev publishable key for customer logos; has a default) |

---

## Project layout

```
src/
  tunnel/          Django project: settings (base/dev/prod), root and org URLs
  marketing/       Public site: homepage and /why-tunnilo/
  authentication/  Login, signup, password reset, Google OAuth
  orgs/ teams/ users/
  agents/          Agents and their operations (what each agent can do)
  tasks/           Inbound work (a Slack thread or a ticket) and its lifecycle
  routines/        Scheduled, multi-step work run by agents
  chats/           Conversations on tasks and agent test benches
  knowledge/ skills/ tools/ integrations/
  channels/        Slack app: webhook, OAuth, diagnostics
  orchestration/   The default journey a request takes
  engine/          Runs agents (CrewAI); knows nothing above itself
  events/          Event bus translating engine frames
  provisioning/    Rows an org needs to exist (teams, defaults)
  dashboard/ ops/ settings_ui/ core/ utils/ website/
templates/         Django + django-cotton templates (pages, partials, components)
static/            CSS (Tailwind input app.css → output.css, marketing.css), JS, images
docs/              Architecture, deploy notes, design tokens, specs
tests/             Browser tests
```

Read [docs/architecture.md](docs/architecture.md) before changing app boundaries. Import rules
between layers are enforced by import-linter (configured in `pyproject.toml`).

---

## Common commands

| Task | Command |
|---|---|
| Run tests | `uv run python manage.py test` |
| Check templates compile | `uv run python manage.py check_templates` |
| Seed platform defaults | `uv run python manage.py seed_platform` |
| Rebuild the demo org only | `uv run python manage.py seed_demo --flush-org` |
| Seed built-in tools | `uv run python manage.py seed_builtin_tools` |
| Diagnose Slack | `uv run python manage.py slack_doctor` |
| Production CSS build | `npm run build:css:prod` |

---

## Marketing site

- Pages: `templates/pages/marketing/home.html` and `why.html`, built from sections in
  `templates/partials/marketing/`.
- Styles: `static/css/marketing.css`, scoped under `.marketing` so the app is unaffected. Login
  and signup reuse it via `templates/cotton/layouts/auth_shell.html`.
- Customer logos come from logo.dev; edit the domain list in `src/marketing/views.py`.
- Product screens are live HTML mock-ups in `static/marketing/demos/`, scaled into frames.
- Photo credits: `static/marketing/img/CREDITS.md`.

---

## Deployment

Deployed with Docker Compose on Dokploy: a `web` container (gunicorn, runs migrations on start)
and `worker` containers (`qcluster`) from the same image. Test the production setup locally
with:

```bash
docker network create dokploy-network   # once
docker compose up --build               # reads .env.docker
```

Full notes, including the one-time database reset and Slack app configuration, are in
[docs/deploy.md](docs/deploy.md).
