# ADR 0003: Ollama as a managed, private runtime

**Status:** Accepted (Phase 1: configuration only; implementation in Phase 4), 2026-11-29

## Context
- Ollama has no authentication. Any local process that can reach its port can use it.
- A customer may already run their own Ollama on the default port 11434.
- The PRD requires protecting the AI runtime from unauthorized access, and installs must not collide with existing software.

## Decision
- The Ollama address is configuration (`LOCALMIND_OLLAMA_BASE_URL`).
- In production, LocalMind will start and supervise its **own** Ollama instance, bound to `127.0.0.1` on a non-default port, with its model directory under LocalMind's data directory.
- The setup wizard may still offer "connect to an existing Ollama", as the PRD requires.
- In development, the default `127.0.0.1:11434` is used.

## Consequences
- Phase 4 needs process supervision (start, health check, restart) for the bundled Ollama.
- Models pulled by a user's own Ollama are not shared with LocalMind's instance unless they connect to it explicitly.
