#!/usr/bin/env sh
set -eu

# Run Alembic migrations against configured DATABASE_URL
python -m alembic upgrade head

# Idempotent baseline & synthetic demonstration seed
python -m app.database.seed
python -m app.cli.seed_research_demo

# Start FastAPI without --reload, honoring cloud proxy headers
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*"
