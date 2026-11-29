#!/usr/bin/env bash
# Run every automated check: backend lint, types, tests; frontend lint, types, tests, build.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT/backend"
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest

cd "$ROOT/frontend"
npm run lint
npm run typecheck
npm test
npm run build
