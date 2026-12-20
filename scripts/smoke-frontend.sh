#!/usr/bin/env bash
# Smoke tests through nginx against the full compose stack (ADR 0016).
# Starts what is needed, runs tests/smoke, then stops only the services this script started.
set -euo pipefail

running() { docker compose ps --services --status running | sort; }

before="$(running)"
docker compose up -d --build --wait frontend

status=0
uv run pytest -m smoke tests/smoke "$@" || status=$?

started="$(comm -13 <(echo "$before") <(running))"
if [ -n "$started" ]; then
  echo "stopping services this run started: $(echo "$started" | tr '\n' ' ')"
  # shellcheck disable=SC2086  # one argument per service name
  docker compose stop $started
fi
exit "$status"
