#!/bin/sh
# Container start command on Render (render.yaml dockerCommand).
# Render runs dockerCommand without a shell and keeps quote characters, so
# anything with && or quotes lives here instead.
# Free instances have no pre-deploy step and stop when idle, so migrations and
# the safety checks run on every start. They run inside gunicorn's master
# process before the port opens (gunicorn.conf.py -> manage.py startup), so
# Django is imported once per cold start instead of four times.
set -eu

if [ -z "${DATABASE_MIGRATE_URL:-}" ]; then
  echo "DATABASE_MIGRATE_URL is not set" >&2
  exit 1
fi

export RUN_STARTUP_TASKS=1
exec gunicorn config.wsgi:application --config gunicorn.conf.py
