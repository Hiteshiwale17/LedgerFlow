#!/usr/bin/env bash
set -euo pipefail

echo "Running database migrations..."
alembic upgrade head

PORT="${PORT:-8000}"
echo "Starting LedgerFlow API on 0.0.0.0:${PORT}..."
exec uvicorn ledgerflow.interfaces.api.app:create_app --factory --host 0.0.0.0 --port "${PORT}"
