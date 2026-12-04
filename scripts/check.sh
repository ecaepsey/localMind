#!/usr/bin/env bash
# Run every automated check: backend lint, types, tests; frontend lint, types, tests, build.
#
# Each step runs through run_step.py: with a time limit, in a temporary folder that is removed
# afterwards, and with all of its processes stopped on timeout, Ctrl+C or termination. Set
# CHECK_TIMEOUT_FACTOR (e.g. 3) to allow more time on a slow machine.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FACTOR="${CHECK_TIMEOUT_FACTOR:-1}"

cd "$ROOT/backend"
uv sync --quiet
# The runner is started directly (not through `uv run`), so signals reach it.
PYTHON="$(uv run --no-sync python -c 'import sys; print(sys.executable)')"

current=""
stop_current() {
  if [ -n "$current" ]; then
    kill -TERM "$current" 2>/dev/null || true
    wait "$current" 2>/dev/null || true
  fi
  exit 130
}
trap stop_current INT TERM

step() {
  local seconds="$1" name="$2" status=0
  shift 2
  "$PYTHON" "$ROOT/scripts/run_step.py" --timeout "$((seconds * FACTOR))" --name "$name" -- "$@" &
  current=$!
  wait "$current" || status=$?
  current=""
  return "$status"
}

# Explicit folders: Ruff never walks generated output, caches or stray files elsewhere.
step 120 "ruff check" uv run --no-sync ruff check src tests evaluation
step 120 "ruff format" uv run --no-sync ruff format --check src tests evaluation
step 600 "mypy" uv run --no-sync mypy src tests
step 900 "pytest" uv run --no-sync pytest

cd "$ROOT/frontend"
step 300 "eslint" npm run lint
step 300 "tsc" npm run typecheck
step 300 "vitest" npm test
step 300 "build" npm run build
