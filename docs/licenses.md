# Dependency and model licenses

Every dependency must allow commercial redistribution. This table records the licenses as understood when each dependency was added. **Re-verify all of them before the first commercial release**, and generate a full transitive list with `pip-licenses` and `license-checker`.

## Backend (runtime)

| Package | License |
|---|---|
| fastapi | MIT |
| starlette | BSD-3-Clause |
| uvicorn | BSD-3-Clause |
| pydantic, pydantic-settings | MIT |
| httpx | BSD-3-Clause |
| SQLite (via Python's stdlib `sqlite3`, bundled with Python) | Public domain |

## Frontend (bundled)

| Package | License |
|---|---|
| react, react-dom | MIT |
| react-markdown, remark-gfm, rehype-highlight | MIT |
| highlight.js | BSD-3-Clause |
| tailwindcss, @tailwindcss/typography | MIT |

Build-only tools (Vite, TypeScript, ESLint, Vitest, pytest, ruff, mypy) are not distributed.

## AI runtime and models

| Component | License | Notes |
|---|---|---|
| Ollama | MIT | Will be redistributed by the installer (Phase 4). |
| Qwen3 (0.6B–32B dense) | Apache 2.0 | Default family. Confirm on each model card. Verified from the bundled license in Ollama: `qwen3:0.6b`, `qwen3:1.7b`, `qwen3:4b` (2026-11-30). |
| Qwen2.5-3B | Qwen Research License | **Not for commercial use. Do not ship.** |
