# ADR 0002: Streaming with Server-Sent Events over POST

**Status:** Accepted, 2026-11-29

## Context
Chat responses must stream to the browser and be stoppable. Options considered: WebSockets, SSE via `EventSource` (GET only), or an SSE-formatted body on a POST read with `fetch`.

## Decision
`POST /api/v1/chat/stream` returns `text/event-stream`. The frontend reads it with `fetch()` and a `ReadableStream`, and parses it with a small tested parser (`lib/sse.ts`).
- Events: `start`, `token`*, then `done` or `error`.
- Errors that occur before the first token become HTTP errors, which the router detects by pulling the first item before responding.
- Stop works by aborting the fetch. The server sees the disconnect and closes the provider stream.

## Consequences
- The request body can carry history and options, and nothing sensitive goes in the URL.
- There is no automatic reconnect. That is acceptable because a broken generation is retried explicitly.
- Plain HTTP works through proxies, with no extra protocol to secure for LAN mode.
