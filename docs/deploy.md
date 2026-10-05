# Deploying this

## The one-time reset

This release moved models between apps, so every migration was regenerated.
The regenerated files reuse names the deployed database has already recorded
as applied (`chats.0001_initial`, `tasks.0001_initial`, …), and Django skips
any `(app, name)` pair it has seen before.

It does not fail quietly. `migrate` refuses outright:

```
django.db.migrations.exceptions.InconsistentMigrationHistory:
Migration chats.0002_initial is applied before its dependency
crewtasks.0001_initial on database 'default'.
```

`docker-entrypoint.sh` runs `set -e`, so the web container exits and never
reaches gunicorn. The site stays down rather than coming up half-migrated —
but it does stay down until the database is dealt with.

**Once**, against the production database:

```sql
DROP SCHEMA public CASCADE;
CREATE SCHEMA public;
```

Then deploy. The web container's `migrate` rebuilds everything from scratch.

This destroys every row: orgs, users, agents, tickets, conversations, and the
Slack connection. There is no migration path that keeps them — restoring the
data would mean hand-written `SeparateDatabaseAndState` migrations plus table
renames for the models that changed app.

After the first deploy:

```bash
# In the web container.
python manage.py createsuperuser
python manage.py seed_platform     # Task Manager, team managers, default crews
# Or Meridian Social Media demo (password = email):
python manage.py seed_demo
# Login: demo1@gmail.com / demo1@gmail.com → http://meridian.<host>/
```

Locally after a migration wipe:

```bash
rm -f db.sqlite3
uv run python manage.py migrate
uv run python manage.py seed_demo
uv run python manage.py runserver
```

`seed_demo --flush-org` rebuilds only Meridian. Idempotent — safe to re-run.

`seed_platform` needs each org to have at least one team, so sign up and
create a team first; it is idempotent, so run it again afterwards.

## Slack

The app is reconnected from **Channels → Slack** in the UI. Do that *before*
saving the Request URL in Slack: the endpoint answers Slack's
`url_verification` handshake only if it can verify the signature against a
connection that already exists, so saving the URL first returns 401 and Slack
refuses it.

**Request URL** — one URL for every workspace, on the bare domain:

```
https://tunnel.certa.dev/channels/webhook/slack/
```

The org is resolved from Slack's own `team_id`, not the hostname, so this is
correct whether or not `SINGLE_TENANT_SUBDOMAIN` is set.

**Bot token scopes** — all of them:

| Scope | Why |
|---|---|
| `app_mentions:read` | the ordinary way a request starts |
| `im:history` | DMs |
| `channels:history` | replies in public channel threads |
| `groups:history` | …in private channels |
| `mpim:history` | …in group DMs |
| `chat:write` | replying at all |
| `chat:write.customize` | replying as the agent's own name and avatar |
| `users:read` | resolving who sent a message |
| `users:read.email` | **the sender's email** |

`users:read.email` is how a Slack account is matched to a person here, and a
sender who cannot be placed is declined rather than given a ticket with no
requester — so without it *every* request is turned away and nothing is ever
created.

Until a workspace has granted it, set `REQUIRE_KNOWN_SENDER=false` in the
deployment's environment. Anyone who can mention the app may then open work,
with the ticket carrying no requester; routing offers such a request the
public groups, the same as it would any stranger. Remove the variable once
the scope lands — the default is on, which is the setting you want.

**Subscribe to bot events**: `app_mention`, `message.im`, `message.channels`,
`message.groups`, `message.mpim`, and `assistant_thread_started` if you want
Slack's assistant pane to open a request.

Anything else Slack sends is ignored by omission — see
`channels/connections/slack_events.py`.

Those `message.*` subscriptions mean Slack sends **every** message in every
channel and DM the app belongs to, most of which is two colleagues talking.
That firehose is dropped in `channels.tasks.receive_slack_event`, before
anything it would cost: two indexed queries per message, no Slack API call and
no event row unless the message is addressed to us or lands in a thread a
ticket already owns.

## Workers

`docker-compose.yml` runs two services off the same image: `web` and `worker`
(`command: ["qcluster"]`), both `restart: unless-stopped`. The worker starts
itself and needs no separate step.

It is not optional. Everything past the webhook — resolving the sender,
opening the ticket, running the crew, posting back — happens on it. With the
worker down, a Slack mention is acknowledged, recorded, and then nothing else
ever happens.

**Both services have to move together.** They run the same image, so
redeploying only `web` leaves a worker running older code — and the new web
then enqueues jobs that worker has never heard of. It fails them silently and
Slack goes quiet, which looks nothing like a deploy problem:

```
channels.tasks.receive_slack_event — Function … is not defined
orchestration.tasks.receive_inbound — unexpected keyword argument 'message'
```

`python manage.py slack_doctor` names this outright, and the worker log prints
`worker: schema is ready, starting the cluster` when it has actually come up
on the new image.

Migrations run only in the web container, deliberately: both share an
entrypoint, and two of them racing the same `CREATE TABLE` fails. The worker
waits for the schema instead of racing it — nothing orders the two containers,
so on a deploy with pending migrations it used to come up against tables that
did not exist and crash-loop its pusher (`relation "django_q_ormq" does not
exist`) until the web container caught up. It recovered on its own, but a
traceback every ten seconds is indistinguishable from a migration that
genuinely failed.

## Capacity

Concurrency is now set by open tabs rather than requests per second. Every
open task pane and group channel holds one gunicorn thread for the life of its
SSE connection (up to 15 minutes), and does not give it back between events
the way the polling it replaced did.

`GUNICORN_THREADS` defaults to 24, so 3 × 24 = 72 concurrent streams — about
what a 250–300 person organisation holds open at peak. Raise
`GUNICORN_WORKERS`/`GUNICORN_THREADS` together if people run out. Every thread
keeps a Postgres connection (`CONN_MAX_AGE`), and the django-q clusters need
roughly 20 more, so **set Postgres `max_connections` to about 200** (the
default 100 is exceeded by 72 + 20 plus admin and migration sessions).

### Workers

Two django-q clusters, same image, different queue:

| service | queue | default `Q_WORKERS` | timeout / retry |
|---|---|---|---|
| `worker` | interactive (chat, anything a person waits on) | 6 | 90s / 120s |
| `worker-background` | `background` (routines, scheduled tickets, tickets a routine opens) | 3 | 900s / 960s |

Each worker process holds CrewAI at roughly 400–500MB, so the worker count is
a memory budget: on an 8GB host that also runs Postgres and web, 9 is about
the ceiling. Tune with `Q_WORKERS_INTERACTIVE` / `Q_WORKERS_BACKGROUND` after
looking at real RSS under load (`docker stats`). Add capacity by running a
second host with only the two worker services, not by raising these past what
memory allows.

Jobs are routed in code with `cluster=` (see `core/queues.py` and
`orchestration/queues.py`). Both workers must be redeployed together with `web`.

The broker stays the database (ORM), deliberately: an unacknowledged job is
re-delivered after `retry`, so a worker killed mid-step by a deploy does not
lose the step. Redis's broker in django-q2 pops a job on read and has no such
acknowledgement.

## Environment

Two settings fail non-fatally, so the app serves pages perfectly while they
are wrong and you only find out when somebody needs them:

* `RESEND_API_KEY` — `Failed to send email to …: API key is invalid` in the
  web log. Signup verification and team invites silently go nowhere.
  Sending is **off by default in production** (`EMAIL_ENABLED`) until the key
  is real, so that failure is not logged once per signup. Set
  `EMAIL_ENABLED=true` in the deployment's environment to turn it back on —
  no code change, no redeploy of a different image.
* `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ZONE_ID` — `Cloudflare purge failed:
  HTTP Error 404`. Custom-domain cache purges do nothing.

The Dockerfile sets placeholder values for both at build time (collectstatic
imports the full settings module), and those never reach the running
container — so a wrong value here is Dokploy's environment, not the image.

## Postgres

The first production `migrate` has now run against real Postgres and applied
cleanly, so the schema is no longer only sqlite-tested. Everything in it is
Django-generated apart from one `RunPython` (`knowledge/0006_refresh_schedule`,
which creates the hourly web-knowledge refresh schedule row), and every index
and constraint name is well inside Postgres' 63-character limit.

## Knowledge (library)

Sources (files, web pages, picked website pages, YouTube videos, text) are
read on the `worker-background` queue by `knowledge.engine`, managed-first:

| Source | Managed (first) | Fallback |
|---|---|---|
| File (PDF, Office, OpenDocument, EPUB, CSV, images — OCR included) | Firecrawl Parse | anydoc, local, no OCR |
| Web page | Firecrawl Scrape | Jina Reader |
| Website | Firecrawl Map (list pages) → batch Scrape (picked pages) | none |
| YouTube | Firecrawl Agent (transcript + what is shown) | Gemini (`GEMINI_API_KEY`) |

* `FIRECRAWL_API_KEY` is required for websites and expected for everything
  else. `FIRECRAWL_AGENT_MAX_CREDITS` caps one video (default 150).
* Originals and the markdown made of them go to the **private** R2 bucket
  (`CLOUDFLARE_R2_*`, plus `CLOUDFLARE_R2_JURISDICTION=eu` for an EU bucket —
  without it R2 answers AccessDenied). Without R2, uploads are refused.
* Credits used are stored per source (`credits_used`, `provider`).
* `knowledge:refresh_due` (hourly) re-reads daily/weekly web sources and
  deletes Add-knowledge drafts untouched for 7 days.
* Queues: docker-compose sets `Q_SPLIT_QUEUES=true` on every service, which
  sends background work to the `background` queue. Leave it unset where only
  one worker runs (local development) — otherwise nothing drains that queue.
