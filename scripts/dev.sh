#!/usr/bin/env bash
# Run backend (http://127.0.0.1:8080) and frontend dev server (http://localhost:5173) together.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

(cd "$ROOT/backend" && uv run python -m localmind) &
BACKEND_PID=$!
trap 'kill $BACKEND_PID 2>/dev/null || true' EXIT

cd "$ROOT/frontend" && npm run dev
