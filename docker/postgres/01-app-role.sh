#!/bin/sh
# Local equivalent of the Neon setup in docs/DEPLOYMENT.md.
# The schema owner (POSTGRES_USER) runs migrations; the application connects
# as a restricted role that cannot bypass row-level security.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE profitpilot_app LOGIN PASSWORD :'app_password'
  NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
GRANT CONNECT ON DATABASE profitpilot TO profitpilot_app;
GRANT USAGE ON SCHEMA public TO profitpilot_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO profitpilot_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO profitpilot_app;
SQL
