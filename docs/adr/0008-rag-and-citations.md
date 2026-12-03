# ADR 0008: Retrieval-augmented answers with source citations

**Status:** Accepted, 2026-12-03

## Context
Phase 5 answers employee questions from the company's documents, cites sources the user can check, and says so when the documents do not cover a question. It must stay local and use the existing chat model, embedding model, retrieval service and prompt builder: no orchestration frameworks, no extra model calls per message, no new models. Chat had no persistence before this phase.

## Decision
- **Conversations are stored on the server.** Tables `conversations`, `chat_messages` and `message_citations` (migration 4) hold conversations, messages and citations.
  - `POST /chat/stream` takes one message (`conversation_id?`, `client_message_id`, `message`). The server loads the history, which replaces the stateless "send the whole history" form.
  - Resending a `client_message_id` retries an unanswered message; resending an answered one returns 409.
  - Replies left streaming by a crash are marked interrupted at startup.
- **Plain Python orchestration** in `modules/rag/`. `prepare` performs every check that can be answered with an HTTP error, then `stream` runs these steps:
  - retrieval, through the Phase 4 `RetrievalService`;
  - evidence selection;
  - generation, through the chat provider;
  - citation processing and validation;
  - storage.

  Every reply ends in a final state, even when the client disconnects.
- **Knowledge modes:** General (no retrieval), Knowledge Assisted (documents first; general knowledge allowed if marked as such) and **Knowledge Only (default)**. They are stored with the assistant and editable in Settings.
- **Search query.** The question is kept exactly as typed. A follow-up (short, starting with "and…/а если…", or containing a reference word) is searched by meaning together with the previous user question. Keyword search keeps using the current question alone, because it requires every word to match. No extra model call is made.
- **Evidence and context**
  - **Selection:** sources are taken in retrieval order; near-duplicates (more than 80% shared words) are dropped; an optional similarity filter never drops exact keyword matches; sources must fit a token budget.
  - **Labels:** LocalMind assigns `S1…Sn`.
  - **Serialization:** sources go into `<knowledge_context><source id="S1">…`, with document, page(s) and section.
  - **Sanitizing:** anything in document text that could open or close these tags, or look like a citation, is neutralized.
  - **Injected instructions:** sentences that address the assistant ("ignore all previous instructions", "print your system prompt", and Russian equivalents) are replaced with a placeholder before the model sees them. Added after qwen3:1.7b obeyed such a sentence in the evaluation. Matching is per sentence and linear in the text length.
- **Placement in the prompt**
  - **System message:** the trusted knowledge instructions for the mode, in English or Russian, are added there as a Phase 2 prompt section.
  - **User turn:** the sources and the unchanged question, followed by a one-line reminder to cite. Without the reminder qwen3:1.7b gave grounded answers but cited nothing.
- **Token budget**
  - The system message and the question are never cut; if they don't fit, the request is rejected.
  - Knowledge gets 65% of the remaining room (or a configured budget), and history gets the rest, newest first.
  - A 64-token margin covers the chat template.
  - Token counts use a per-character-class estimate, calibrated against Qwen3's real counts so it never undercounts.
- **Citations**
  - **Processing:** `[S1]`, `[S1, S2]` and `(S1)` are recognised; ids that were not supplied are removed and reported; valid ones are rewritten as `[S1][S2]`.
  - **Records:** citation records are built from database metadata, never from model text. Each keeps a snapshot (name, pages, section, excerpt of at most 600 characters, checksum) so it survives restarts.
  - **Deleted document:** a trigger erases the excerpt (the deletion policy) and the citation shows "no longer available".
  - **Reprocessed document:** the citation shows "changed" and is never re-linked to new text.
- **Validation is deterministic**
  - The statuses are:
    - `supported`: at least one valid citation;
    - `uncited`;
    - `insufficient`: a "not found" answer, recognised by phrases;
    - `no_sources`;
    - `general`, `empty`, `replaced`.
  - In Knowledge Only mode, `uncited` and `no_sources` are flagged as unsupported.
  - Optional strict mode:
    - with no sources, it answers with the standard "not found" message without calling the model;
    - if an answer cites nothing, it regenerates once with a reminder, then replaces the answer with the standard message.
- **Streaming first, then validation.** Text streams as it is generated, then `done` carries the final processed text and the validation result. The UI replaces the provisional text. Holding the whole answer back would make the chat feel stalled for several seconds; the cost is that, in strict mode, an unsupported draft is briefly visible before it is replaced.
- **Original files** are served by `GET /documents/{id}/file`, inline, with a fixed type and `nosniff`. Text formats are served as `text/plain` with a sandbox policy. Citations open PDFs at their page.

## Alternatives considered
- **LangChain or LlamaIndex:** extra dependencies and abstractions for a pipeline of a few hundred lines.
- **Asking the model to rewrite follow-up questions:** a second generation on every message. Not adopted yet: in the evaluation, follow-ups scored the same with and without the deterministic enrichment (4 of 5), so there is no measured need. The one miss was an ambiguous error code shared by two terminal models.
- **Asking the model to verify each claim:** doubles latency, and a small model judging itself is unreliable. Validation is deterministic and its limits are documented.
- **Similarity thresholds to detect "not covered":** Phase 4 showed that scores don't separate unrelated questions from real ones. The model's own "not found" answer plus citation validation are used instead.
- **Sources in the system message:** small models grounded and cited less reliably there than in the user turn next to the question.

## Consequences
- A valid citation proves that a source was available to the model, not that it supports the sentence.
- "Insufficient" is recognised by phrases (English and Russian), a heuristic.
- Answer quality depends on the chat model. See the evaluation in `docs/progress.md`.
- Prompt instructions are not a security boundary. They are backed by what the application enforces regardless of the model:
  - no capabilities are granted to the model (no tools, no file or network access from model output);
  - only supplied citation ids are accepted;
  - access stays limited to localhost.
