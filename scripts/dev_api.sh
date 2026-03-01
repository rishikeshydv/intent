#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

# Prefer the local venv if present.
if [[ -f ".venv/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source ".venv/bin/activate"
fi

# Only watch source directories; ignore storage/agent_workspaces to prevent reload loops
# during repo cloning/patch application/PR creation.
exec python3 -m uvicorn backend.main:app \
  --reload \
  --reload-dir backend \
  --reload-dir services \
  --reload-dir ingestion \
  --reload-dir processing \
  --reload-dir models \
  --reload-dir config \
  --port "${PORT:-8000}"

