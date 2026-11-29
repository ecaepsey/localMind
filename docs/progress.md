# Development progress

## Phase 1: Local AI Core (closed 2026-11-29)

Milestone: a working local AI chat that talks to Ollama through the LocalMind backend and streams responses to the browser.

Phase 1 was closed with the browser UI checks unverified, by owner decision. The open items are carried over to Phase 2 (see "Carried over from Phase 1" below). Final state at close: 40 backend tests and 15 frontend tests pass, and 2 integration tests pass against real Ollama. Ruff, mypy strict, ESLint, and tsc are clean.

| Task | Status | Verification |
|---|---|---|
| T0 Toolchain & repo bootstrap | ✅ Done | uv 0.13.10 (Python 3.12), Ollama 0.40.19 running as a brew service. qwen3:0.6b and qwen3:1.7b pulled. |
| T1 Backend skeleton | ✅ Done | Covered by the backend suite: 37 tests pass; ruff and mypy strict are clean. |
| T2 Provider protocol + FakeProvider | ✅ Done | Covered by the backend suite: 37 tests pass; ruff and mypy strict are clean. |
| T3 OllamaProvider | ✅ Done | Mocked-transport tests pass. `pytest -m integration` passes against real Ollama 0.40.19 with qwen3:0.6b (2026-11-29). Checked by hand: `think: false` returns the answer in `content` with no `thinking` field. With `think: true`, the reasoning is captured separately (integration test). Verified end to end with `LOCALMIND_ENABLE_THINKING=true`: only the answer is streamed. |
| T4 ChatService + SSE endpoint | ✅ Done | Backend suite passes. Manual `curl -N` with qwen3:1.7b (2026-11-29): tokens arrive progressively about 7 ms apart, in the order `start` → `token`… → `done` with usage. Aborting the client cancels generation in Ollama. Ollama down returns 503 `ai_runtime_unavailable` (retryable). A missing model returns 404 `model_not_found`. No message content appears in the server log. |
| T5 /health and /models | ✅ Done | Covered by the backend suite: 37 tests pass; ruff and mypy strict are clean. |
| T6 Frontend skeleton | ✅ Done | `npm run lint`, `typecheck`, `test`, and `build` pass. |
| T7 Chat UI | ⏭️ Closed, browser checks carried over | 15 Vitest tests pass. The API behaviour behind each checklist item has been checked with curl (see below). The visual browser checks have **not** been run and are carried over to Phase 2. |
| T8 Single-process production mode | ✅ Done | Frontend built. `uv run python -m localmind` alone serves `GET /` (200 text/html) and the API at 127.0.0.1:8080 (2026-11-29). |
| T9 Documentation | ✅ Initial | README, architecture, ADRs 0001–0004, licenses, CLAUDE.md. |

### Manual E2E checklist (T7/T8), as of close
"API" means the backend behaviour was checked with curl on 2026-11-29. "UI" means it still needs a person in the browser.
- [ ] Send a message; tokens appear progressively. (API ✅, UI pending)
- [ ] Markdown and code blocks render with highlighting; raw HTML is shown as text. (UI pending)
- [ ] Stop during generation leaves the partial reply marked "Generation stopped", and Ollama stops generating. (API ✅: a client abort cancels the Ollama task. UI label pending)
- [ ] Stop Ollama, then send: you get the "AI runtime is not reachable" error with Retry. Start Ollama, Retry, and it succeeds. (API ✅: 503 retryable, then success after restart. UI pending)
- [ ] The status badge reflects runtime down, model missing, and ready. (API ✅: `/health` reports `unavailable`, `not_installed`, and `ok`. UI pending)
- [ ] New conversation clears the chat. (UI pending)
- [ ] Copy copies the reply. (UI pending)
- [ ] A follow-up question uses earlier context. (API ✅. UI pending)
- [ ] With thinking enabled, "Thinking…" pulses while the model reasons, expands to show the text, and switches to "Thought process" once the answer starts. (API ✅, UI pending)
- [x] `python -m localmind` alone serves the built UI at http://127.0.0.1:8080.

### Known limitations (at Phase 1 close)
- With `LOCALMIND_ENABLE_THINKING=true`, reasoning is streamed as `thinking` SSE events and shown in a collapsible "Thinking…" / "Thought process" section above the reply. It is never sent back as history. Checked with curl on 2026-11-29 (164 `thinking` events, then the answer). Reducer tests pass. The UI rendering has not been checked in a browser yet. If thinking uses up `max_response_tokens`, the reply contains only the reasoning, plus the "maximum length" note. Ollama 0.40 thinks by default when `think` is omitted, so the chat service always sends an explicit boolean.
- Token counting is an estimate (about 4 characters per token).
- Conversations live in browser memory only. Conversation persistence arrives in a later phase (it is not part of Phase 2).
- There is no authentication. The server is safe only because it binds to localhost; auth arrives in a later phase (it is not part of Phase 2).
- The frontend bundle is about 580 kB (highlight.js common languages). This is acceptable for a local app; revisit if needed.

## Phase 2: Business Profile and Assistant Configuration (in progress)

Objective: turn LocalMind from a generic local chatbot into a configurable, business-specific assistant. Persistent business profile and assistant configuration, a PromptBuilder, a settings API, and a Settings page. Out of scope: RAG, embeddings, document ingestion, authentication.

Decisions (approved 2026-11-29):
- The custom system prompt **extends** the built-in instructions (`LOCALMIND_SYSTEM_PROMPT`) and never replaces them.
- Field length limits apply, plus a save-time check that the composed system prompt uses at most half of the input budget (`context_window - max_response_tokens`). `context_window` stays at 4096.
- The database lives in `LOCALMIND_DATA_DIR`, defaulting to the per-user application data folder for the OS.
- Preferred language is free text. Empty means "reply in the user's language".
- The settings API is unauthenticated like the rest of the API (safe only because of localhost binding). Updates use `PUT`, which cross-site pages cannot send without CORS.
- SQLite via stdlib `sqlite3` with a built-in migration runner (ADR 0005). No new dependencies.

| Task | Status | Verification |
|---|---|---|
| T0 Scope and docs | ✅ Done | This table, ADR 0005, auth notes corrected. |
| T1 Database and migrations | ✅ Done | `db/` with stdlib `sqlite3`, `LOCALMIND_DATA_DIR` with a per-OS default. 9 tests: fresh migrate, idempotent re-run, only pending migrations run, a failed migration rolls back completely, a newer schema is refused, data survives reopening. |
| T2 Config repository | ✅ Done | `modules/assistant/` models and `ConfigRepository`. 5 tests: defaults when unsaved, save and read back, Unicode and list order, survives a reopen (simulated restart), profile and assistant independent. |
| T3 PromptBuilder | ✅ Done | `modules/chat/prompt.py`. 10 tests: exact layout, empty sections left out, custom prompt extends the built-in instructions, context sections last (future RAG hook), trimming keeps the current message, oversize message rejected. |
| T4 Chat integration | ✅ Done | `ChatService` reads config per request (via `asyncio.to_thread`). All Phase 1 chat tests still pass. New tests: saved config reaches the next prompt without a restart, model choice does not change the prompt, history is kept after the configured prompt. |
| T5 REST API | ✅ Done | `GET`/`PUT /api/v1/business-profile` and `/api/v1/assistant`, mirrored in `types.ts`. 21 tests: save and read back, trimming, 11 validation cases (nothing saved on rejection), `configuration_too_long`, JSON sent as `text/plain` rejected (CSRF), survives app recreation on the same data dir, saved config reaches the model. |
| T6 Settings page | ✅ Built, browser check pending | `/settings` page with both forms, character counters, client-side limits, server error messages, an unsaved-changes guard (in-app confirm and `beforeunload`). 9 new Vitest tests (form logic, client). Lint, typecheck and build pass, and the backend serves `/settings`. **Not yet clicked through in a browser.** |
| T7 End-to-end verification | 🟡 API verified, browser pending | Real server with qwen3:1.7b, 2026-11-29 (see below). |

### T7 results (real Ollama, qwen3:1.7b, configured through the API)
- ✅ Startup applies migration 1. A restart applies nothing and the configuration is intact.
- ✅ Unconfigured chat behaves as in Phase 1.
- ✅ The model knows the configured name, company, industry and description ("I am Bean, an assistant for Alatau Coffee Roasters…"), and answers from the description (hours, delivery).
- ✅ Response rules: a required closing sentence was followed in every answer, and "never invent prices" was followed.
- ✅ Switching to qwen3:0.6b per request leaves the configuration unchanged, and that model also knows the company.
- ✅ No configuration or message text appears in the server log.
- ❌ Scope restriction: "politely decline unrelated questions" was ignored 3 out of 3 times (it wrote a football poem), whether given as a responsibility or a response rule.
- ⚠️ Preferred language: with a simple configuration, Russian was followed 3 out of 3 times after strengthening the wording to "Always reply in X…". With the full test configuration, qwen3:1.7b answered English questions in English 3 out of 3 times. The prompt sent through the app was identical to a direct Ollama call, so this is a model limitation, not a bug.
- Conclusion: the configuration reliably reaches the model. How well the rules are followed depends on the model. qwen3:1.7b follows identity, facts and simple formatting rules, but not refusals or language overrides. A larger model (for example qwen3:4b or 8b) should be evaluated before claiming those acceptance criteria.

### Browser checks still to run
- [ ] Settings: both forms load, save, show "Saved", show counters and limit errors, and show the `configuration_too_long` message. The unsaved-changes warning appears on navigation and on reload.
- [ ] Chat after saving settings uses the new configuration without a reload.

### Carried over from Phase 1
- [ ] Run the unchecked browser items in the Phase 1 checklist above: streaming, Markdown and raw-HTML escaping, the "Generation stopped" label, Retry with Ollama down, status badge states, New conversation, Copy, follow-up context, and the thinking display.
