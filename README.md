# LocalMind

LocalMind is a self-hosted AI platform for businesses: a private AI assistant that runs entirely on your own hardware. The philosophy is **Download. Install. Run.**

> **Status:** Phase 1 (Local AI Core) is in development. See [docs/progress.md](docs/progress.md).
> There is no installer yet. The steps below are for developers.

## Requirements (development)

| Tool | Version | Install (macOS) |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | latest; it installs Python 3.12 for you | `brew install uv` |
| Node.js | 20+ | `brew install node` |
| [Ollama](https://ollama.com) | 0.9+ | `brew install ollama` |

## Quick start

```bash
# 1. Start the AI runtime and pull a model
ollama serve                      # or run the Ollama app
ollama pull qwen3:1.7b            # default chat model (~1.4 GB)

# 2. Backend
cd backend
uv sync
uv run python -m localmind        # http://127.0.0.1:8080  (API docs: /api/docs)

# 3. Frontend (separate terminal)
cd frontend
npm install
npm run dev                       # http://localhost:5173, proxies /api to the backend
```

Or run both with `scripts/dev.sh`.

### Production-style single process

```bash
cd frontend && npm run build      # writes into backend/src/localmind/static/
cd ../backend && uv run python -m localmind
# open http://127.0.0.1:8080
```

## Configuration

All settings use environment variables with the `LOCALMIND_` prefix, or a `backend/.env` file.
See [.env.example](.env.example) for the full list. The most useful ones:

- `LOCALMIND_DEFAULT_MODEL` sets the chat model (default `qwen3:1.7b`).
- `LOCALMIND_OLLAMA_BASE_URL` sets the Ollama address (default `http://127.0.0.1:11434`).
- `LOCALMIND_PORT` sets the port (default `8080`).
- `LOCALMIND_DATA_DIR` sets where the database is stored (default: the OS user data folder, for example `~/Library/Application Support/LocalMind` on macOS).

The business profile and assistant (name, responsibilities, response rules, custom prompt) are configured on the **Settings** page at http://127.0.0.1:8080/settings. Changes apply to the next message. Out of the box the assistant and the interface are in Russian. Set another preferred language in Settings, or switch the interface with the EN/RU selector.

## Testing

```bash
scripts/check.sh                  # all lint, type checks, tests and builds

cd backend && uv run pytest -m integration   # opt-in: needs Ollama running with qwen3:0.6b
```

## Documentation

- [Architecture](docs/architecture.md)
- [Architecture decision records](docs/adr/)
- [Dependency and model licenses](docs/licenses.md)
- [Development progress](docs/progress.md)
