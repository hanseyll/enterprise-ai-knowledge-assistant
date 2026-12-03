#!/bin/sh
# Entry point for single-service hosts (Render): migrate, then serve.
# Migrations are idempotent; PORT is set by the platform (8000 when unset).
set -e
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --no-server-header
