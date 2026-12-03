# LocalMind

LocalMind is a self-hosted AI platform for businesses: a private AI assistant that runs entirely on your own hardware. The philosophy is **Download. Install. Run.**

> **Status:** Phase 5 (answers from documents with source citations) is implemented. See [docs/progress.md](docs/progress.md).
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
- `LOCALMIND_DATA_DIR` sets where the database and documents are stored (default: the OS user data folder, for example `~/Library/Application Support/LocalMind` on macOS).
- `LOCALMIND_MAX_UPLOAD_MB` sets the largest accepted document (default `50`).

The business profile and assistant (name, responsibilities, response rules, custom prompt) are configured on the **Settings** page at http://127.0.0.1:8080/settings. Changes apply to the next message. Out of the box the assistant and the interface are in Russian. Set another preferred language in Settings, or switch the interface with the EN/RU selector.

## Knowledge base

Upload PDF, Markdown (.md) or text (.txt) documents on the **Knowledge base** page at http://127.0.0.1:8080/knowledge. Drag files in or pick several at once. Each file is stored on this computer, its text is extracted and split into chunks in the background, and its status goes from *Waiting* to *Processing* to *Ready*. Failed documents show the reason and can be retried. Everything works offline. Scanned PDFs without a text layer are not supported yet.

To search by meaning, LocalMind needs a local embedding model (BGE-M3, about 1.2 GB). The Knowledge Base page shows whether it is installed and offers an **Install model** button with download progress; no terminal is needed. Documents are then prepared for search automatically, including documents uploaded earlier. Try it at http://127.0.0.1:8080/knowledge/search. Without the model, search still works on exact words. In chat, the assistant answers questions about the company from these documents and marks its sources as clickable numbers `[1]`; each opens the passage, its page and section, and the original document. When the documents do not cover a question it says so. The **Knowledge** section of Settings chooses the mode: *Company knowledge only* (default), *Knowledge assisted* (may add general knowledge, marked as such) or *General assistant* (no documents). Conversations are kept on this computer and listed beside the chat.

Developers can also install the model with `ollama pull bge-m3`.

## Testing

```bash
scripts/check.sh                  # all lint, type checks, tests and builds

cd backend && uv run pytest -m integration   # opt-in: needs Ollama with qwen3:0.6b (and bge-m3, else skipped)

# Retrieval quality and performance (need Ollama with bge-m3)
cd backend && uv run python -m evaluation.evaluate_retrieval --distractors 2000
cd backend && uv run python -m evaluation.benchmark          # light defaults (all-minilm)
cd backend && uv run python -m evaluation.evaluate_rag       # answers with qwen3:1.7b and bge-m3
```

## Documentation

- [Architecture](docs/architecture.md)
- [Architecture decision records](docs/adr/)
- [Dependency and model licenses](docs/licenses.md)
- [Development progress](docs/progress.md)
