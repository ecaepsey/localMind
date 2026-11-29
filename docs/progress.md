# Development progress

## Phase 1: Local AI Core (in progress)

Milestone: a working local AI chat that talks to Ollama through the LocalMind backend and streams responses to the browser.

| Task | Status | Verification |
|---|---|---|
| T0 Toolchain & repo bootstrap | ✅ Done | uv 0.13.10 (Python 3.12), Ollama 0.40.19 running as a brew service. qwen3:0.6b and qwen3:1.7b pulled. |
| T1 Backend skeleton | ✅ Done | Covered by the backend suite: 37 tests pass; ruff and mypy strict are clean. |
| T2 Provider protocol + FakeProvider | ✅ Done | Covered by the backend suite: 37 tests pass; ruff and mypy strict are clean. |
| T3 OllamaProvider | ✅ Done | Mocked-transport tests pass. `pytest -m integration` passes against real Ollama 0.40.19 with qwen3:0.6b (2026-11-29). Checked by hand: `think: false` returns the answer in `content` with no `thinking` field. With `think: true`, the reasoning is captured separately (integration test). Verified end to end with `LOCALMIND_ENABLE_THINKING=true`: only the answer is streamed. |
| T4 ChatService + SSE endpoint | ✅ Done | Backend suite passes. Manual `curl -N` with qwen3:1.7b (2026-11-29): tokens arrive progressively about 7 ms apart, in the order `start` → `token`… → `done` with usage. Aborting the client cancels generation in Ollama. Ollama down returns 503 `ai_runtime_unavailable` (retryable). A missing model returns 404 `model_not_found`. No message content appears in the server log. |
| T5 /health and /models | ✅ Done | Covered by the backend suite: 37 tests pass; ruff and mypy strict are clean. |
| T6 Frontend skeleton | ✅ Done | `npm run lint`, `typecheck`, `test`, and `build` pass. |
| T7 Chat UI | 🟡 Backend side verified, browser pending | 13 Vitest tests pass. The API behaviour behind each checklist item has been checked with curl (see below). The visual browser checks have not been run yet. |
| T8 Single-process production mode | ✅ Done | Frontend built. `uv run python -m localmind` alone serves `GET /` (200 text/html) and the API at 127.0.0.1:8080 (2026-11-29). |
| T9 Documentation | ✅ Initial | README, architecture, ADRs 0001–0004, licenses, CLAUDE.md. |

### Manual E2E checklist (T7/T8)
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

### Known limitations
- With `LOCALMIND_ENABLE_THINKING=true`, reasoning is streamed as `thinking` SSE events and shown in a collapsible "Thinking…" / "Thought process" section above the reply. It is never sent back as history. Checked with curl on 2026-11-29 (164 `thinking` events, then the answer). Reducer tests pass. The UI rendering has not been checked in a browser yet. If thinking uses up `max_response_tokens`, the reply contains only the reasoning, plus the "maximum length" note. Ollama 0.40 thinks by default when `think` is omitted, so the chat service always sends an explicit boolean.
- Token counting is an estimate (about 4 characters per token).
- Conversations live in browser memory only. Persistence arrives in Phase 2.
- There is no authentication. The server is safe only because it binds to localhost; auth arrives in Phase 2.
- The frontend bundle is about 580 kB (highlight.js common languages). This is acceptable for a local app; revisit if needed.
