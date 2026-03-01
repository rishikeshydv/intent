#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if ! command -v railway >/dev/null 2>&1; then
  echo "railway CLI not found in PATH"
  exit 1
fi

if [[ -z "${RAILWAY_API_TOKEN:-}" ]]; then
  echo "RAILWAY_API_TOKEN is not set."
  exit 2
fi

services=("$@")
if [[ "${#services[@]}" -eq 0 ]]; then
  services=(intent-api intent-ui)
fi

for s in "${services[@]}"; do
  if [[ "${s}" == "intent-ui" ]]; then
    railway up ui --service intent-ui --detach --path-as-root
  else
    railway up --service intent-api --detach
  fi
done

