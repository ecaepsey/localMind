# ADR 0009: Knowledge base administration

**Status:** Accepted, 2026-12-04

## Context
Phase 6 lets a non-technical administrator manage LocalMind in the browser: documents and collections, several assistants with their own documents, background processing, system health, and local backups. It must stay offline, keep existing data, and add no external services. There are no user accounts yet; the server listens on localhost only.

## Decision
- **Collections** are a many-to-many grouping (`collections`, `document_collections`, migration 5). Deleting a collection keeps its documents.
- **Disabled documents** (`documents.enabled`) stay stored, processed and indexed, so switching them on again is instant; they are never retrieved.
- **Several assistants** reuse the Phase 2 `assistant_config` table: the existing row becomes the default assistant, with columns for the default flag and for "all collections", and a table of allowed collections. Each assistant has its own knowledge settings. A conversation stores its assistant (`conversations.assistant_id`); deleting the assistant sets it to NULL, which means the default. The Phase 2/5 endpoints keep working on the default assistant.
- **Retrieval enforces access**, not prompts: one SQL condition (`document_scope`) used by both keyword and semantic search keeps only enabled documents and, for a limited assistant, members of its collections. For restricted searches the query is compared with every in-scope embedding (`vec_distance_cosine` over `chunk_embeddings`) instead of filtering the vector table's nearest neighbours, which could otherwise leave a small collection with no results. An unrestricted search that filtering left short falls back to the same comparison. Measured on 50,000 chunks with 1,024 dimensions: 63 ms for a 1% collection and 168 ms for a collection holding everything, against 55 ms unrestricted.
- **Replace** keeps the document's id, collections and enabled flag, stores the new file under a new name, resets processing in one transaction and only then deletes the old file. The document is not searchable while it is processed again; old citations show "changed".
- **Rename** changes the display name only: names are not part of chunks, search text or embeddings.
- **Processing** has no new job table. Extraction state is the documents' status (Phase 3 queue); indexing state is derived from the index (Phase 4). Cancelling sets `failed` with code `cancelled` (no schema change, and retry works as before). Pause and resume are an in-memory event persisted in `app_state`; work in progress finishes, and a document claimed at the moment of pausing is put back.
- **Health** combines runtime, model, processing, disk and database state into one verdict (`good`, `attention`, `problem`) with stable issue codes the UI translates and links to a fix. CPU and memory come from `psutil` (BSD-3-Clause, approved). Repairs reuse existing operations: rebuild the keyword index, rebuild the vector table from stored vectors, remove leftover document folders, compact the database (VACUUM, with processing paused).
- **Backups** are ZIP files in `<data dir>/backups` with a manifest (format version, app and schema versions, size and SHA-256 of every file):
  - the database comes from SQLite's online backup API (consistent while chat and processing continue), optionally without conversations, and VACUUMed;
  - uploads, replacements and deletions of document files are refused (409 `backup_in_progress`) while files are copied, so the snapshot and files match;
  - AI model weights are never included.
- **Restore** treats the archive as untrusted and changes nothing until it is fully checked:
  - expected member names only, no links or encryption, every checksum, schema not newer than this version, free disk space for the declared sizes;
  - the current data is backed up first (`before-restore-…`);
  - the archive is extracted next to the live data to paths built from validated names, checked with `integrity_check`, and migrated.

  Only then does LocalMind enter maintenance mode (API requests get 503 `maintenance`; it waits up to 60 s for running requests, such as an answer being written), stop the background workers, and swap the data by renames recorded in a state file. Any failure renames the previous data back; a crash in the middle is rolled back at the next start.

## Alternatives considered
- **A job table for processing:** a second source of truth beside the documents' status and the index; the existing state already answers every question the jobs page asks.
- **sqlite-vec partition or metadata columns for collection filtering:** rebuilds every vector table and cannot express many-to-many membership; the exact in-scope comparison is fast enough at the measured scale.
- **Download-only backups:** no restore from the browser after a crash without keeping the file; keeping them in the data folder was approved.
- **Restart the process to restore:** would need a supervisor and leave the browser without feedback; the in-process swap stops only what touches the data.

## Consequences
- An assistant limited to collections is not a security boundary: collections are not user authorization, and anyone who can reach localhost can use the administration. Authentication is out of scope for Phase 6.
- Backups are not encrypted and contain all documents (and conversations when included).
- Restoring on Windows relies on no file being open during the swap; requests and workers are stopped first, but this was not tested on Windows.
- Restricted semantic search costs grow linearly with the size of the allowed collections.
