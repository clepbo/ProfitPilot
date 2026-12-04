#!/bin/sh
# Runs once before each deploy where the host has a pre-deploy step (Render
# preDeployCommand on paid plans). Same steps as a cold start in bin/start.sh:
# migrate as the schema owner (DATABASE_MIGRATE_URL), check that the app role
# (DATABASE_URL) cannot bypass row-level security, run the deploy checks.
set -eu

if [ -z "${DATABASE_MIGRATE_URL:-}" ]; then
  echo "DATABASE_MIGRATE_URL is not set" >&2
  exit 1
fi

python manage.py startup
