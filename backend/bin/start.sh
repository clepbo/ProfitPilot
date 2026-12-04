#!/bin/sh
# Container start command on Render (render.yaml dockerCommand).
# Render runs dockerCommand without a shell and keeps quote characters, so
# anything with && or quotes lives here instead.
# Free instances have no pre-deploy step, so migrations and the RLS role
# check run here before the web server starts.
set -eu

./bin/predeploy.sh
exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --timeout 60 \
  --access-logfile -
