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
| `main.py` | `create_app()` factory: middleware, routers, provider and database lifecycle, static frontend. |
| `core/` | Settings (`LOCALMIND_*`), logging, error envelope and mapping. |
| `api/` | `/api/v1` router aggregation and FastAPI dependencies. |
| `providers/base.py` | `AIProvider` protocol, domain types and errors. **Business logic depends only on this.** |
| `providers/ollama.py` | Ollama implementation (`/api/chat` NDJSON streaming, `/api/tags`, `/api/version`). |
| `providers/fake.py` | Deterministic provider for tests and offline UI work. |
| `db/` | SQLite access via stdlib `sqlite3` and the built-in migration runner (ADR 0005). Migrations run at startup. |
| `modules/assistant/` | `BusinessProfile` and `AssistantConfiguration` models, `ConfigRepository`, and the `/business-profile` and `/assistant` API. No provider or model dependency. |
| `modules/documents/` | Knowledge base documents (ADR 0006): `upload.py` (streamed multipart), `storage.py` (files), `repository.py` (SQLite), `extraction/` (PDF, Markdown, text), `chunking.py`, `pipeline.py` + `isolation.py` (one file in a child process), `worker.py` (queue dispatcher), `service.py`, `router.py`. No provider dependency. |
| `modules/knowledge/` | Embeddings and search (ADR 0007): `store.py` (indexes, embeddings, sqlite-vec), `indexer.py` (background indexing), `keyword.py` (FTS5), `retrieval.py` (`RetrievalService`: semantic, keyword, hybrid), `download.py` (model install), `service.py`, `router.py`. No chat or generation dependency. |
| `providers/embeddings.py`, `providers/ollama_embeddings.py` | Embedding provider interface and its Ollama implementation (`/api/embed`, `/api/tags`, `/api/pull`), separate from the chat provider. |
| `core/activity.py` | Tracks chat answers in progress so background indexing can yield. |
| `modules/conversations/` | Conversation, message and citation persistence; `/conversations` and `/chat/messages/{id}/sources`. |
| `modules/rag/` | Answers from documents (ADR 0008): `query.py` (search query, follow-ups), `context.py` (evidence selection, source ids, safe serialization), `budget.py` (token budget), `prompt.py` (knowledge instructions per mode), `citations.py` (citation processing and validation), `service.py` (orchestration and streaming events). |
| `modules/chat/` | Request schemas, `PromptBuilder` (system message layout, context trimming), `ChatService`, SSE encoding, router. |
| `modules/system/` | `/health` and `/models`. |
| `modules/collections/` | Collections and document membership (Phase 6, ADR 0009). |
| `modules/jobs/` | `ProcessingControl` (pause/resume, kept in `app_state`) and the jobs overview over extraction and indexing; no job table of its own. |
| `modules/admin/` | Dashboard overview, diagnostics (runtime, models, `psutil` resources, storage, database and index checks) and repairs. Reads other modules' state only. |
| `modules/backup/` | Backup archive format and validation (`archive.py`), the data swap with rollback and crash recovery (`swap.py`), and the background backup/restore service. |
| `desktop/` | Installed app (Phase 7, ADR 0010): `launcher.py` (single instance, port choice, server supervision, browser, `--stop`), `instance.py`, `processes.py` (Windows job object; detached update installer), `autostart.py` (per-user Run entry), `update_recovery.py` (record or roll back an update). |
| `providers/runtime.py`, `providers/ollama_runtime.py` | The AI runtime as a process: use a running Ollama, or run LocalMind's private one (installed binary or the pinned, verified download), supervised and stopped with LocalMind. |
| `modules/setup/` | First-launch wizard backend: hardware detection, model recommendation, saved progress, preparation (runtime and model downloads); `/system/desktop`, `/system/autostart`, `/system/shutdown`. |
| `modules/updates/` | Signed release information (Ed25519), installer download and verification, backup and hand-over to the installer. |
| `core/maintenance.py` | Maintenance mode during a restore: API requests are refused (503 `maintenance`) except the restore status and `/health`. |

The dependency direction is router → service → `AIProvider` protocol. Concrete providers are only constructed in `main.py`.

### Chat streaming flow (Phase 5)

`POST /api/v1/chat/stream {conversation_id?, client_message_id, message, model?}` stores the message, then streams `start`, `retrieval` (started → completed/fallback/empty/unavailable/failed), `sources`, `thinking`/`token`, optionally `retry` (strict mode), then `done` (final text, citations, validation) or `error`. The knowledge mode decides whether documents are searched; sources go into the user turn as `<knowledge_context>`, the mode's trusted instructions into the system message. The Phase 1 description below still applies to generation, cancellation and errors, except that history now comes from the database.

### Chat streaming flow (Phase 1)

1. `POST /api/v1/chat/stream` validates the request. Only `user`/`assistant` roles are allowed, and the last message must be `user`.
2. `ChatService` reads the business profile and assistant configuration from SQLite on every request, so saved changes apply to the next message without a restart. `PromptBuilder` composes the system message in this order: the built-in instructions (`LOCALMIND_SYSTEM_PROMPT`), identity, business, responsibilities, response rules, language, the custom system prompt, then context sections. Context sections are the extension point for future RAG results and tool descriptions. Empty sections are left out. The scaffolding (headings, fixed sentences and the default built-in instructions) is written in Russian when the preferred language is Russian, and in English otherwise, because small models follow a language much more reliably when the whole prompt uses it. An explicit `LOCALMIND_SYSTEM_PROMPT` is used as is in every language. The builder then keeps the most recent history that fits within `context_window - max_response_tokens` and always keeps the current message. Tokens are estimated per script: ASCII at 4 characters per token, Cyrillic at 2.5, and other characters at 1. Measured on Qwen3, English averages about 4.6 and Russian about 2.8, so the estimate errs high.
3. The router pulls the **first** stream item before responding. If the runtime is down, the model is missing, or generation fails immediately, the client gets a proper HTTP status (503/404/502) with the error envelope.
4. The remaining items are encoded as SSE: `start`, then `thinking`* and `token`*, then `done` or `error`. `thinking` events are sent only when `LOCALMIND_ENABLE_THINKING=true`. The UI shows them in a collapsible "Thinking" section, and they are never sent back as conversation history.
5. When the client disconnects (the Stop button), Starlette cancels the response generator. Closing it closes the provider generator, which closes the HTTP stream to Ollama and stops generation.

### Configuration

- Stored in `localmind.db` in `LOCALMIND_DATA_DIR`. The default is the OS user data folder: `~/Library/Application Support/LocalMind`, `%LOCALAPPDATA%\LocalMind`, or `$XDG_DATA_HOME/localmind`.
- `GET`/`PUT /api/v1/business-profile` and `GET`/`PUT /api/v1/assistant`. A `PUT` is a full replacement. Strings are trimmed and length-limited.
- A save is rejected with `configuration_too_long` (422) if the composed system message would use more than half of `context_window - max_response_tokens`, so the conversation always keeps room.
- An install that was never configured uses preferred language "Русский" and generic Russian responsibilities and response rules (`DEFAULT_*` in `modules/assistant/models.py`). Unsaved settings read as these defaults; once saved, the stored values are used, even if empty.
- The configuration has no link to the model, so changing `LOCALMIND_DEFAULT_MODEL` or the per-request `model` never changes it.

### Documents

```
upload (multipart, streamed) → .incoming/{random}.part (SHA-256, size limit)
  → content check → duplicate check → {documents_dir}/{id}/original.ext → row 'uploaded'
  → dispatcher claims → child process: extract → chunk → result
  → one transaction: replace chunks + 'processed' (or 'failed' with a code)
```

- Files live in `LOCALMIND_DOCUMENTS_DIR` (default `documents/` in the data directory). Directories are 0700 and files 0600 on POSIX. The API never returns paths.
- States: `uploaded` (waiting), `processing`, `processed` (text extracted and chunked; **not** embedded), `failed` (`error_code` + `error_message`).
- `POST /api/v1/documents` (field `file`, one file), `GET /documents` (`q`, `status`, `offset`, `limit`, plus `stats` and `max_upload_bytes`), `GET /documents/{id}`, `/status`, `/chunks`, `POST /{id}/retry`, `POST /{id}/reprocess`, `DELETE /{id}`.
- Chunk metadata for citations: `page_start`/`page_end` (PDF), `section_title`/`section_path` (Markdown headings, PDF bookmarks), `chunk_index`, `token_count`, `content_checksum`.
- Chunking (`chunking.py`): whole blocks are packed up to 400 estimated tokens. Oversized blocks are split at sentences, then lines, then words, then characters. Code is split at lines, with its fences repeated. A 50-token overlap of whole sentences is added, never from code. The 512-token maximum is never exceeded. Parts are always exact slices of the extracted text.

### Knowledge (embeddings and search)

```
processed document ─notify─▶ indexer: target index for the configured model + digest
  → chunks whose checksum has no embedding → batches of 8 → Ollama /api/embed
  → chunk_embeddings (vector blob) + vec_<index> (sqlite-vec)   [per batch, resumable]
search: query → embed with the active index's model → vec_<index> k-NN ─┐
        query → FTS5 chunk_search (BM25)  ─────────────────────────────┤→ RRF → top k
        every candidate is joined back to current chunks of processed documents
```

- Indexing status (`waiting_for_model`, `queued`, `indexing`, `indexed`, `failed`, `stale`) is computed from the data; only failures are stored.
- Every search keeps only enabled documents and, for an assistant limited to collections, only their members (`keyword.document_scope`, used by both the keyword and the semantic query). A restricted semantic search compares the query with every in-scope embedding instead of filtering the vector table's nearest neighbours, so a small collection is never crowded out (ADR 0009).
- `GET /knowledge/status`, `POST /knowledge/search`, `GET /knowledge/indexing`, `POST /knowledge/reindex`, `POST /documents/{id}/reindex`, `GET /embeddings/model`, `POST /embeddings/model/download`.
- Retrieved text is untrusted document content. Phase 5 passes it to the model only inside sanitized source tags, under instructions to treat it as data; the application grants the model no capabilities, so injected instructions cannot act beyond the answer text.

### Administration (Phase 6)

- Collections: `GET`/`POST /collections`, `PUT`/`DELETE /collections/{id}`. Documents: `PATCH /documents/{id}` (filename, enabled, collection ids; renaming never reprocesses), `POST /documents/{id}/replace`, `POST /documents/{id}/cancel`, `POST /documents/bulk`; the list filters by `enabled` and `collection` (an id or `none`).
- Assistants: `GET`/`POST /assistants`, `GET`/`PUT`/`DELETE /assistants/{id}`, `POST /assistants/{id}/default`. `/assistant` and `/assistant/knowledge` edit the default assistant. A conversation stores its assistant; `POST /chat/stream` takes `assistant_id` for a new conversation.
- Processing: `GET /jobs`, `POST /jobs/pause|resume|retry-failed|cancel-queued`.
- Health: `GET /admin/overview`, `GET /system/diagnostics`, `POST /system/checks` (adds `PRAGMA quick_check`), `POST /system/repair`.
- Backups: `GET`/`POST /backups`, `GET /backups/status`, `POST /backups/upload` (raw body), `GET /backups/{name}/download`, `POST /backups/{name}/verify|restore`, `DELETE /backups/{name}`.

```
backup:  SQLite online backup → snapshot (optionally without conversations, VACUUMed)
         + original files (file changes refused meanwhile) → ZIP with manifest + SHA-256
restore: verify archive → back up current data → extract next to live data → integrity
         check + migrate → maintenance mode → stop workers → rename swap (state file)
         → reopen and start workers → delete previous data; any failure renames back
```

### Error envelope

```json
{"error": {"code": "ai_runtime_unavailable", "message": "...", "retryable": true}}
```

An optional `details` object carries machine-readable context, for example the existing document for `document_duplicate` or `max_bytes` for `file_too_large`.

## Frontend (`frontend/src/`)

| Path | Responsibility |
|---|---|
| `api/` | Typed contracts that mirror the backend, plus the fetch client. |
| `lib/sse.ts` | Incremental SSE parser (`EventSource` cannot POST). |
| `features/chat/` | Reducer-based chat state, `useChat` hook (streaming, stop, retry), UI components. |
| `features/documents/` | Knowledge Base page (`/knowledge`: drag-and-drop uploads over XHR with progress, counters, search, paginated table, auto-refresh while processing) and document page (`/knowledge/{id}`: facts, errors, retry/reprocess/delete, text preview, technical details with chunks). |
| `features/settings/` | Company profile page, the shared assistant and knowledge form fields (`fields.tsx`, also used by the Assistants page), client-side limits that mirror the backend, unsaved-changes guard. |
| `features/admin/` | Administration section (`/admin…`): layout with side menu, Overview, Collections, Assistants, Processing, System health and Backup pages; shared pieces (`ui.tsx`, `hooks.ts`, `useConfirm.tsx` in-app confirmation dialog, `paths.ts`). |
| `i18n/` | UI translations (Russian default, English), `I18nProvider` and `useI18n`, with the choice stored in `localStorage`. API errors are translated by their stable `code`. English shows the server's message, which can be more specific. |
| `features/knowledge/` | Search-model card (install with progress), search readiness labels, and the `/knowledge/search` page (results with sources, advanced mode and diagnostics). |
| `features/chat/` (Phase 5) | Server-backed conversations (`/c/{id}`), conversation list, knowledge badge, retrieval progress, clickable citations, source list and preview. |
| `lib/navigation.ts` | Minimal `pushState` routing (`/`, `/c/{id}`, `/admin`, `/admin/{section}`, `/settings`, `/knowledge`, `/knowledge/search`, `/knowledge/{id}`). The backend serves `index.html` for any non-API path. |
| `components/StatusBadge.tsx` | Polls `/health` and shows runtime and model status. |

Model output is rendered as Markdown with raw HTML disabled.

## Security posture

- The server binds to `127.0.0.1` only.
- `TrustedHostMiddleware` rejects foreign `Host` headers, which blocks DNS-rebinding access from malicious websites.
- No CORS headers are sent, so cross-origin pages cannot read responses.
- Message content, document text and search queries are never logged; logs carry IDs, sizes, counts, modes, durations and error codes only.
- Embeddings are created by the local Ollama and stored only in the local database; there are no external embedding or vector services.
- Uploaded files are untrusted: never executed, parsed in a time-limited child process, stored under generated names with owner-only permissions, and never sent anywhere.
- There is no authentication yet. This is acceptable only because of localhost binding, and authentication arrives in a later phase. Administration (including backup download and restore) has the same protection as the rest of the API. Collections limit what an assistant searches; they are not access control.
- Backup archives are untrusted when restored: only expected member names (no absolute paths, `..`, links or encryption), checksums from the manifest, declared sizes checked against free disk space, `integrity_check`, and extraction to paths built from validated names, never `extractall`. Backups are not encrypted.
- `SameOriginMiddleware` rejects any `POST`/`PUT`/`PATCH`/`DELETE` to `/api/` whose `Origin` header does not match the `Host` (403 `cross_origin_request`). This matters because a multipart upload or a body-less `POST` needs no CORS preflight. Requests without `Origin` (curl, local scripts) are allowed. The Vite dev proxy rewrites `Origin` to the backend's.

## Installed app (Phase 7)

```
LocalMind.exe (launcher, job object) ── single-instance lock, free port, restarts on crash
   └─ LocalMind.exe --serve (FastAPI) ── finds Ollama, or runs the private one:
         └─ ollama serve (127.0.0.1:11435, private; never an external Ollama)
```
The setup wizard (`/setup`) runs on first launch; updates and rollback are described in ADR 0010.

## Installation-driven decisions

See [adr/](adr/). In short:
- one process and one port;
- no import-string or reload-based startup;
- all configuration comes from the environment or `.env`, with no hardcoded paths;
- the Ollama address is configurable, so the installer can run a private Ollama instance.
