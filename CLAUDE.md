# CLAUDE.md

LocalMind is a self-hosted AI platform (FastAPI backend, React frontend, Ollama runtime). The full PRD is maintained by the product owner. Current phase and status are in `docs/progress.md`. Implement only the approved phase.

## Commands
- All checks: `scripts/check.sh`
- Backend (in `backend/`): `uv sync`, `uv run python -m localmind`, `uv run pytest`, `uv run pytest -m integration` (needs Ollama), `uv run ruff check . && uv run ruff format .`, `uv run mypy src tests`
- Frontend (in `frontend/`): `npm run dev`, `npm test`, `npm run lint`, `npm run typecheck`, `npm run build` (outputs to `backend/src/localmind/static/`)

## Rules
- Business logic depends on `providers/base.py` only; never import `httpx` or Ollama details outside `providers/`.
- Keep startup packaging-friendly: start uvicorn from code with an app object, no import strings, no reload, no hardcoded paths. All config goes through `LOCALMIND_*` settings.
- Default bind is `127.0.0.1`. Never widen it or add CORS without an explicit requirement.
- Never log message content or secrets.
- Backend: Python 3.12, mypy strict, ruff. Frontend: TypeScript strict.
- When API contracts change, update both `backend/.../schemas.py` and `frontend/src/api/types.ts`.
- Every new dependency or model must allow commercial use; record it in `docs/licenses.md`.
- Update `docs/progress.md` after each task. Do not claim something works unless it has been tested.
