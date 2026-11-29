# ADR 0004: Qwen3 as the default model family

**Status:** Accepted, 2026-11-29

## Context
Models must be licensed for commercial distribution. Within Qwen2.5, licenses differ by size: **Qwen2.5-3B uses the Qwen Research License, which prohibits commercial use**, while most other sizes are Apache 2.0. Llama and Gemma come with custom terms.

## Decision
- Default to **Qwen3**, which is published under Apache 2.0 across sizes.
- Development uses `qwen3:1.7b`, and integration tests use `qwen3:0.6b`.
- Qwen3 reasoning ("thinking") output is disabled by default (`think: false`, `LOCALMIND_ENABLE_THINKING`).

## Consequences
- The approved-models manifest (Phase 2/3) must record the license for every entry. Each model card must be re-checked before it is added to the manifest.
- Sending `think` to models without reasoning support may be rejected by Ollama. Verify this when non-Qwen3 models are added, and send the flag only for models that support it if needed.
