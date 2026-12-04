#!/bin/sh
# Runs once before each deploy (Render preDeployCommand).
# 1. Migrations run as the schema owner (DATABASE_MIGRATE_URL), because the
#    application role is deliberately not allowed to change the schema.
# 2. The application role (DATABASE_URL) is checked: it must not be able to
#    bypass row-level security. A misconfigured role fails the deploy.
set -eu

if [ -z "${DATABASE_MIGRATE_URL:-}" ]; then
  echo "DATABASE_MIGRATE_URL is not set" >&2
  exit 1
fi

DATABASE_URL="$DATABASE_MIGRATE_URL" python manage.py migrate --noinput
python manage.py check_db_role
python manage.py check --deploy --fail-level WARNING
