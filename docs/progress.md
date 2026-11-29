# Development progress

## Phase 1: Local AI Core (in progress)

Milestone: a working local AI chat that talks to Ollama through the LocalMind backend and streams responses to the browser.

| Task | Status | Verification |
|---|---|---|
| T0 Toolchain & repo bootstrap | ⚠️ Partial | git repo and frontend toolchain are ready. **Blocked:** `uv` (Python 3.12) and Ollama are not installed on the dev machine; system Python is 3.9. |
| T1 Backend skeleton | 📝 Written, untested | Needs Python 3.12 to run. |
| T2 Provider protocol + FakeProvider | 📝 Written, untested | |
| T3 OllamaProvider | 📝 Written, untested | Unit tests use a mocked transport; the integration test needs Ollama. |
| T4 ChatService + SSE endpoint | 📝 Written, untested | |
| T5 /health and /models | 📝 Written, untested | |
| T6 Frontend skeleton | ✅ Done | `npm run lint`, `typecheck`, `test`, and `build` pass. |
| T7 Chat UI | 🟡 Built, not verified end-to-end | 13 Vitest tests pass (SSE parser, chat reducer). The manual browser checklist is pending a running backend and Ollama. |
| T8 Single-process production mode | 🟡 Written | Frontend builds into `backend/src/localmind/static/`. Backend serving is untested. |
| T9 Documentation | ✅ Initial | README, architecture, ADRs 0001–0004, licenses, CLAUDE.md. |

### Manual E2E checklist (T7/T8), still to run
- [ ] Send a message; tokens appear progressively.
- [ ] Markdown and code blocks render with highlighting; raw HTML is shown as text.
- [ ] Stop during generation leaves the partial reply marked "Generation stopped", and Ollama stops generating.
- [ ] Stop Ollama, then send: you get the "AI runtime is not reachable" error with Retry. Start Ollama, Retry, and it succeeds.
- [ ] The status badge reflects runtime down, model missing, and ready.
- [ ] New conversation clears the chat.
- [ ] Copy copies the reply.
- [ ] A follow-up question uses earlier context.
- [ ] `python -m localmind` alone serves the built UI at http://127.0.0.1:8080.

### Known limitations
- Token counting is an estimate (about 4 characters per token).
- Conversations live in browser memory only. Persistence arrives in Phase 2.
- There is no authentication. The server is safe only because it binds to localhost; auth arrives in Phase 2.
- The frontend bundle is about 580 kB (highlight.js common languages). This is acceptable for a local app; revisit if needed.
