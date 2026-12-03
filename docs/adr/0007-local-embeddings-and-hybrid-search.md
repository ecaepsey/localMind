# ADR 0007: Local embeddings and hybrid search

**Status:** Accepted, 2026-12-03

## Context
Phase 4 adds semantic and keyword retrieval over the Phase 3 chunks. It must stay inside one process and one SQLite file, work offline once the model is installed, run on CPU-only machines, survive restarts, and never return deleted or outdated text. The retrieval service will be reused by chat in Phase 5.

## Decision
- **Embeddings come from the existing Ollama instance** (`/api/embed`), through an `EmbeddingProvider` interface kept separate from the chat provider. The default model is **BGE-M3** (MIT, 1.16 GB, 1024 dimensions, multilingual), set with `LOCALMIND_EMBEDDING_MODEL`. Administrators install it from the Knowledge Base page (`/api/pull` with progress). Its size is shown before downloading; nothing is downloaded automatically.
- **Vector search uses sqlite-vec** (MIT/Apache-2.0, brute-force cosine search). The extension is loaded only into connections that need it (`Database.transaction(vector=True)`, about 3 ms). `chunk_embeddings.vector` (float32) is the source of truth, and each `vec_<index id>` table can be rebuilt from it. If the extension cannot be loaded, keyword search keeps working and searches report `semantic_unavailable`.
- **Embeddings are keyed by content checksum per index**, not by chunk id. A chunk is indexed when its checksum has an embedding in the index. Indexing state is computed from the data: there is no job table, only a table of failures. This gives:
  - existing documents are indexed without re-uploading;
  - interrupted runs resume per batch;
  - reprocessed text that did not change is not embedded again;
  - identical passages are embedded once.
- **Every search joins back** from vectors to current chunks (through the checksum) and to processed documents. Deleted or reprocessed text can therefore never be returned, even before unused embeddings are pruned.
- **One index per model version** (name plus Ollama digest), with at most one active and one building index. A model change or an updated model builds a new index while the previous one keeps serving searches. The new index is activated and the old one dropped when nothing is left to index. Queries are embedded with the active index's model, so vectors from different models are never compared.
- **Keyword search uses FTS5** (`unicode61`), kept in sync with `document_chunks` by triggers and covering chunk text and section headings.
  - Each query term is a quoted phrase, so identifiers such as `ERR_CONNECTION_TIMEOUT`, `/api/v1/payments` or `DEVICE-X200` match exactly, and operators typed by the user are inert.
  - Cyrillic words of 5 or more letters are matched by their stem as a prefix, because the tokenizer has no Russian morphology.
- **Hybrid search fuses the two ranked lists with Reciprocal Rank Fusion** (k=60, 20 candidates each).
  - In hybrid mode a keyword match counts only when the chunk contains **every** query word.
  - In the evaluation, matching any word let common words push the best semantic result out of the top 5, and lowering the keyword weight did not fix that.
  - Keyword-only mode and the keyword fallback match any word.
  - Fallbacks are explicit: the response reports `effective_mode` and `warnings`.
- **Resource use:**
  - one indexer, batches of 8 chunks;
  - one embedding request at a time from the indexer (search queries are embedded separately);
  - between batches the indexer waits up to 30 s for in-progress chat answers (`core/activity.py`);
  - Ollama unloads the embedding model 1 minute after its last use (`LOCALMIND_EMBEDDING_KEEP_ALIVE`).

## Alternatives considered
- **numpy brute force over an in-memory matrix:** about 10× faster per query (3 ms at 50,000 vectors), but it keeps every vector in RAM (about 200 MB at 50,000) and adds a dependency. Because `chunk_embeddings.vector` is the source of truth, it can replace sqlite-vec without a data migration if needed.
- **A separate vector database (Qdrant, Chroma, pgvector):** an extra service or server, against the installation goals.
- **A job queue table for indexing:** state that must be kept consistent with the chunks. Deriving progress from the data cannot drift.
- **A similarity threshold:** the evaluation showed no value that separates unrelated questions from answerable ones (unrelated queries reached 0.49, answerable ones went as low as 0.43), so there is none by default (`LOCALMIND_SEARCH_MIN_SIMILARITY`).

## Consequences
- Each vector is stored twice: once as a blob, once in sqlite-vec. That is about 8 KB per distinct chunk at 1024 dimensions.
- While a new index is building, documents uploaded meanwhile are searchable by meaning only after the switch. They are searchable by keyword at once.
- Search quality depends on the embedding model. Scores are ranking signals, not probabilities or a guarantee that an answer is correct.
- sqlite-vec is pre-1.0 and has no Windows ARM wheel; the fallback above covers it.
