# ADR 0001: AI provider abstraction

**Status:** Accepted, 2026-11-29

## Context
The PRD requires model-provider independence. Ollama is the first runtime, and llama.cpp, vLLM and LM Studio may follow.

## Decision
- Business logic depends on the `AIProvider` protocol in `providers/base.py`, which provides `chat`, `stream_chat`, `list_models`, `health_check` and `aclose`.
- Domain types (`ChatMessage`, `ChatChunk`, `ChatResult`, `GenerationOptions`, `ModelInfo`, `ProviderHealth`) and errors (`ProviderUnavailable`, `ModelNotFound`, `ProviderResponseError`) are provider-neutral.
- `stream_chat` is an async generator. It yields chunks and ends with exactly one `ChatResult`, and **closing it must cancel generation**.
- Model download and removal are **not** part of this protocol. They will be a separate `ModelManager` protocol in Phase 2, so providers that can't manage models still fit.

## Consequences
- The chat service and routers are tested with `FakeProvider` without a model.
- Adding a runtime means implementing one class with no changes to business logic.
- Ollama-specific features (for example `keep_alive`) need a provider-neutral option first, or must stay inside the provider.
