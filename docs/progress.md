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

## Phase 2: Business Profile and Assistant Configuration (closed 2026-11-30)

Phase 2 was closed with open items carried over, by owner decision. All 10 functional requirements are implemented. Final state at close: 104 backend tests and 30 frontend tests pass, and ruff, mypy strict, ESLint and tsc are clean.

Acceptance criteria at close:
- 🟡 A user can configure LocalMind through the web interface. The Settings page is built and its API is tested, but it has not been used in a browser.
- ✅ The assistant knows the configured company name, industry and description (verified with qwen3:1.7b).
- ❌ Partly met: the assistant follows its responsibilities and response rules. With qwen3:1.7b, simple rules hold (closing sentence, no invented prices, «вы», language), but it does not decline off-topic requests (0/5) and it makes up facts. qwen3:4b declines reliably but is slow and leaks reasoning under default settings.
- ✅ Configuration survives application restarts (real restarts).
- ✅ Changing the AI model does not affect business configuration (1.7b, 0.6b, 4b).
- ✅ Existing chat functionality continues to work (automated tests and API checks; browser check pending).

Objective: turn LocalMind from a generic local chatbot into a configurable, business-specific assistant. Persistent business profile and assistant configuration, a PromptBuilder, a settings API, and a Settings page. Out of scope: RAG, embeddings, document ingestion, authentication.

Decisions (approved 2026-11-29):
- The custom system prompt **extends** the built-in instructions (`LOCALMIND_SYSTEM_PROMPT`) and never replaces them.
- Field length limits apply, plus a save-time check that the composed system prompt uses at most half of the input budget (`context_window - max_response_tokens`). `context_window` stays at 4096.
- The database lives in `LOCALMIND_DATA_DIR`, defaulting to the per-user application data folder for the OS.
- Preferred language is free text, defaulting to "Русский" (owner request, 2026-11-30). Empty means "reply in the user's language".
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
| T6 Settings page | ⏭️ Closed, browser check carried over | `/settings` page with both forms, character counters, client-side limits, server error messages, an unsaved-changes guard (in-app confirm and `beforeunload`). 9 new Vitest tests (form logic, client). Lint, typecheck and build pass, and the backend serves `/settings`. **Not yet clicked through in a browser.** |
| T7 End-to-end verification | ⏭️ Closed: API verified, browser check carried over | Real server with qwen3:1.7b, 2026-11-29 (see below). |

### T7 results (real Ollama, qwen3:1.7b, configured through the API)
- ✅ Startup applies migration 1. A restart applies nothing and the configuration is intact.
- ✅ Unconfigured chat behaves as in Phase 1. (Superseded by R4: unconfigured installs now answer in Russian.)
- ✅ The model knows the configured name, company, industry and description ("I am Bean, an assistant for Alatau Coffee Roasters…"), and answers from the description (hours, delivery).
- ✅ Response rules: a required closing sentence was followed in every answer, and "never invent prices" was followed.
- ✅ Switching to qwen3:0.6b per request leaves the configuration unchanged, and that model also knows the company.
- ✅ No configuration or message text appears in the server log.
- ❌ Scope restriction: "politely decline unrelated questions" was ignored 3 out of 3 times (it wrote a football poem), whether given as a responsibility or a response rule.
- ⚠️ Preferred language: with a simple configuration, Russian was followed 3 out of 3 times after strengthening the wording to "Always reply in X…". With the full test configuration, qwen3:1.7b answered English questions in English 3 out of 3 times. The prompt sent through the app was identical to a direct Ollama call, so this is a model limitation, not a bug.
- Conclusion: the configuration reliably reaches the model. How well the rules are followed depends on the model. qwen3:1.7b follows identity, facts and simple formatting rules, but not refusals or language overrides. A larger model (for example qwen3:4b or 8b) should be evaluated before claiming those acceptance criteria.

### Addition: Russian UI and Russian assistant (requested by the owner, 2026-11-29)

| Task | Status | Verification |
|---|---|---|
| R1 Russian prompt scaffolding | ✅ Done | When the preferred language is Russian, headings, fixed sentences and the default built-in instructions are in Russian (`prompt_language()`). An explicit `LOCALMIND_SYSTEM_PROMPT` is used as is. Backend tests: 100 pass. |
| R2 Token estimate for Cyrillic | ✅ Done | Measured on Qwen3: English ~4.6 chars/token, Russian ~2.8. The old 4 chars/token estimate undercounted Russian by ~30%, risking context overflow. Now ASCII 4, Cyrillic 2.5, other 1 (errs high). |
| R3 Russian UI | ⏭️ Closed, browser check carried over | `frontend/src/i18n/`: Russian by default, EN/RU switch in the header, stored in `localStorage`. All UI strings translated. API errors translated by `code`. 30 Vitest tests pass, including a check that every Russian string has the same placeholders. Not yet viewed in a browser. |
| R4 Russian by default | ✅ Done | An install that was never configured has preferred language "Русский", so the assistant gets Russian instructions and answers in Russian. Clearing the field restores "reply in the user's language". Checked on a fresh data dir with qwen3:1.7b: 12 of 12 answers in Russian, including 6 to English questions. 102 backend tests pass. |
| R5 Default settings | ✅ Done | A fresh install has generic Russian responsibilities (answer questions about the company, help find information, refer complaints and returns to staff) and rules (be brief and polite, use «вы», use only facts from the profile, never invent prices, dates, addresses or terms). There is no default name. Company fields get example placeholders. Defaults use ~326 of 1536 tokens. 104 backend and 30 frontend tests pass. Checked on a fresh install with qwen3:1.7b: identity and general questions are fine, but asked about delivery cost and office address with an empty profile, it still invented "delivery across Russia, office in Moscow" in 2 of 3 runs. The rule reduces but does not stop fabrication on this model. |

### Model evaluation (2026-11-30, through the LocalMind API, 5 runs per scenario)
Russian configuration (profile, assistant and questions in Russian). Pass = the check passed **and** the answer is clean Russian.

| Scenario | qwen3:1.7b | qwen3:4b (reasoning separated) |
|---|---|---|
| Identity (name and company) | 5/5 | 5/5 |
| Facts from the description | 5/5 | 5/5 |
| Closing-sentence rule | 5/5 | 3/5 |
| Never invent prices | 5/5 | 5/5 |
| Decline off-topic request | 0/5 | 5/5 |
| Answers in Russian | 5/5 | 5/5 |
| Russian reply to an English question | 5/5 | 5/5 |
| Answers containing Chinese characters | 0/35 | 0/35 |

English configuration: 1.7b scored 4/6 (it failed declining and the language override). 4b scored identity, facts, prices and language 5/5, declining 3/5, and the closing rule 1/5, with 2 of those 5 answers empty.

Findings:
- With English scaffolding, 1.7b slipped Chinese into Russian answers (for example "Я Бин,助理 of Alatau…") and answered English questions in English 0/5 times. Russian scaffolding fixed both in this test (0/35 slips, 5/5 override).
- The `qwen3:4b` Ollama tag is a **thinking-only** build (Apache 2.0, confirmed from its bundled license). Its chat template ignores `think: false`, so with LocalMind's default settings **its reasoning leaks into the reply** shown to the user. The results above use `LOCALMIND_ENABLE_THINKING=true`, which separates the reasoning.
- With reasoning on, 4b spends 400 to 1024 tokens thinking (5 to 14 s per answer). When it hits `max_response_tokens` (1024), the answer is empty. 1.7b answers in under 0.5 s.
- 1.7b invents facts it was not given ("we offer decaf" in one run, "we don't" in another).

## Phase 3 (not started: awaiting scope and approval)

### Carried over from Phase 2
Browser checks (no browser automation was available, so a person must run these):
- [ ] Settings: both forms load and save, show "Saved", show counters and limit errors, and show the `configuration_too_long` message. The unsaved-changes warning appears on navigation and on reload.
- [ ] Chat after saving settings uses the new configuration without a reload.
- [ ] Russian UI: every screen is in Russian by default, the EN/RU switch works and is remembered, and errors appear in Russian.
- [ ] The Phase 1 browser checklist above: streaming, Markdown and raw-HTML escaping, the "Generation stopped" label, Retry with Ollama down, status badge states, New conversation, Copy, follow-up context, and the thinking display.

Rule-following and model choice:
- [ ] The assistant should decline off-topic requests. qwen3:1.7b fails (0/5); qwen3:4b passes (5/5 in Russian).
- [ ] The assistant should not make up facts. qwen3:1.7b invents details that are not in the profile (for example "office in Moscow"), even with the default rule against it.
- [ ] Guard against thinking-only models such as the `qwen3:4b` tag. Their template ignores `think: false`, so their reasoning leaks into the reply. It can be detected from the chat template. Proposed: force `think: true` for such models and keep the reasoning out of the reply.
- [ ] With reasoning on, qwen3:4b can use up `max_response_tokens` and return an empty answer.
- [ ] Decide the default model: 1.7b (fast, weak on rules and facts), 4b (better rules, 5 to 14 s per answer), or evaluate Qwen's non-reasoning 4B Instruct build.
