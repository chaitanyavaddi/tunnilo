#!/bin/sh
set -e

# The worker service (see docker-compose.yml) runs this same image with
# `command: ["qcluster"]` — it's the process that actually drains
# django-q2's ORM-broker queue (tasks.tasks.route_task and friends); without
# it, enqueued tasks just sit as rows and nothing ever picks them up.
#
# Migrations run ONLY in the web path below, not here: both containers share
# this entrypoint, and running `migrate --noinput` unconditionally in both
# raced them against each other applying the same pending migration —
# concurrent CREATE TABLE on the same Postgres table fails with a duplicate
# key on pg_type_typname_nsp_index. One migrator is enough; the worker just
# needs the schema to already be there by the time it starts.
if [ "$1" = "qcluster" ]; then
    # Wait for the schema before starting, rather than racing it. Nothing
    # orders these two containers, so on any deploy with pending migrations
    # the cluster used to come up against tables that did not exist yet and
    # crash-loop its pusher — "relation django_q_ormq does not exist", a
    # traceback every ten seconds until the web container caught up. It
    # recovered on its own, but the noise is indistinguishable from a
    # migration that genuinely failed, which is the worst property for a
    # deploy log to have.
    #
    # `migrate --check` exits non-zero while anything is unapplied, and also
    # while the database is simply unreachable — both are reasons to wait, but
    # only one of them resolves on its own, so the message names both rather
    # than asserting the happy one. A worker sitting here forever is a
    # database it cannot reach, not a slow deploy.
    until python manage.py migrate --check >/dev/null 2>&1; do
        echo "worker: waiting — migrations pending, or the database is unreachable"
        sleep 3
    done
    echo "worker: schema is ready, starting the cluster"
    exec python manage.py qcluster
fi

python manage.py migrate --noinput

# gthread, not sync: several views hold a connection open for a while and a
# sync worker can only ever serve one request at a time. --timeout is
# generous for the same reason — a multi-agent delegation call can legitimately
# run long before it sends its first byte.
#
# The thread count is set by the live streams, not by traffic. Every open task
# pane and every open group channel holds one thread for the life of its SSE
# connection (up to 15 minutes — events.stream.MAX_SECONDS), so concurrency
# here is "tabs people have open", not "requests per second". At the old 3x4
# a dozen open tabs would have taken the site down, because a stream does not
# give its thread back between events the way the polling it replaced did.
#
# The ceiling above this is Postgres: CONN_MAX_AGE keeps a connection per
# thread, so workers x threads has to stay comfortably under the server's
# max_connections (100 by default) with room for the django-q worker's own.
# 3 x 24 = 72 streams, plus ~20 django-q connections (workers, pushers, monitors), which is why the
# Postgres behind this needs max_connections raised to ~200 (docs/deploy.md). Streaming threads are almost entirely asleep, so
# they cost connections and memory rather than CPU.
# --max-requests is the web half of the same problem django-q solves with
# max_rss: a worker that has once imported CrewAI keeps it for the life of the
# process, so memory only ever climbs. Recycling on a request count hands it
# back. The jitter stops all three workers reaching the limit on the same
# request and restarting together. A streaming response in flight is allowed
# to finish — gunicorn only replaces a worker between requests.
exec gunicorn tunnel.wsgi:application \
    --bind 0.0.0.0:8000 \
    --worker-class gthread \
    --workers "${GUNICORN_WORKERS:-3}" \
    --threads "${GUNICORN_THREADS:-24}" \
    --timeout "${GUNICORN_TIMEOUT:-180}" \
    --max-requests "${GUNICORN_MAX_REQUESTS:-400}" \
    --max-requests-jitter "${GUNICORN_MAX_REQUESTS_JITTER:-50}" \
    --access-logfile - \
    --error-logfile -
