# Architecture

LocalMind is a **modular monolith**. A single backend process serves the API and the compiled web app. AI inference is delegated to a local runtime (Ollama) behind a provider interface.

```
Browser ──HTTP/SSE──▶ LocalMind backend (FastAPI, 127.0.0.1:8080) ──HTTP──▶ Ollama (127.0.0.1:11434)
                       ├── /api/v1/*   JSON + SSE API
                       └── /*          compiled React app (SPA fallback)
```

## Backend (`backend/src/localmind/`)

| Path | Responsibility |
|---|---|
| `__main__.py` | Process entry point. Starts uvicorn from code with an app object (PyInstaller- and service-friendly). |
| `main.py` | `create_app()` factory: middleware, routers, provider lifecycle, static frontend. |
| `core/` | Settings (`LOCALMIND_*`), logging, error envelope and mapping. |
| `api/` | `/api/v1` router aggregation and FastAPI dependencies. |
| `providers/base.py` | `AIProvider` protocol, domain types and errors. **Business logic depends only on this.** |
| `providers/ollama.py` | Ollama implementation (`/api/chat` NDJSON streaming, `/api/tags`, `/api/version`). |
| `providers/fake.py` | Deterministic provider for tests and offline UI work. |
| `modules/chat/` | Request schemas, `ChatService` (system prompt, context trimming), SSE encoding, router. |
| `modules/system/` | `/health` and `/models`. |

The dependency direction is router → service → `AIProvider` protocol. Concrete providers are only constructed in `main.py`.

### Chat streaming flow

1. `POST /api/v1/chat/stream` validates the request. Only `user`/`assistant` roles are allowed, and the last message must be `user`.
2. `ChatService` prepends the system prompt and keeps the most recent messages that fit within `context_window - max_response_tokens`. Phase 1 estimates tokens at about 4 characters per token.
3. The router pulls the **first** stream item before responding. If the runtime is down, the model is missing, or generation fails immediately, the client gets a proper HTTP status (503/404/502) with the error envelope.
4. The remaining items are encoded as SSE: `start`, then `thinking`* and `token`*, then `done` or `error`. `thinking` events are sent only when `LOCALMIND_ENABLE_THINKING=true`. The UI shows them in a collapsible "Thinking" section, and they are never sent back as conversation history.
5. When the client disconnects (the Stop button), Starlette cancels the response generator. Closing it closes the provider generator, which closes the HTTP stream to Ollama and stops generation.

### Error envelope

```json
{"error": {"code": "ai_runtime_unavailable", "message": "...", "retryable": true}}
```

## Frontend (`frontend/src/`)

| Path | Responsibility |
|---|---|
| `api/` | Typed contracts that mirror the backend, plus the fetch client. |
| `lib/sse.ts` | Incremental SSE parser (`EventSource` cannot POST). |
| `features/chat/` | Reducer-based chat state, `useChat` hook (streaming, stop, retry), UI components. |
| `components/StatusBadge.tsx` | Polls `/health` and shows runtime and model status. |

Model output is rendered as Markdown with raw HTML disabled.

## Security posture (Phase 1)

- The server binds to `127.0.0.1` only.
- `TrustedHostMiddleware` rejects foreign `Host` headers, which blocks DNS-rebinding access from malicious websites.
- No CORS headers are sent, so cross-origin pages cannot read responses.
- Message content is never logged.
- There is no authentication yet. This is acceptable only because of localhost binding, and authentication arrives in Phase 2.

## Installation-driven decisions

See [adr/](adr/). In short:
- one process and one port;
- no import-string or reload-based startup;
- all configuration comes from the environment or `.env`, with no hardcoded paths;
- the Ollama address is configurable, so the installer can run a private Ollama instance.
