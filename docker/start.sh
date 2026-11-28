#!/bin/sh
# Starts Padelak inside the Docker container.
set -e

# Create / update the database tables.
alembic upgrade head

# Register the photos/videos in media/pages/ (home, shop, ...).
python -m app.cli sync-page-media

# Live demo: fill an empty database with demo clubs, coaches, players, shop and tournaments.
# On free hosting the disk is wiped on every restart, so the demo resets itself.
if [ "$ENVIRONMENT" = "demo" ]; then
  python -m app.cli seed-demo
fi

# PORT is set by hosts like Render; 8000 otherwise.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" \
  --workers "${WEB_WORKERS:-2}" --proxy-headers --forwarded-allow-ips='*'
