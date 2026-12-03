# ADR 0006: Local document processing

**Status:** Accepted, 2026-12-03

## Context
Phase 3 turns uploaded PDF, Markdown and TXT files into source-aware chunks for a future RAG pipeline. Everything has to run locally, without external services, inside a single process that will be packaged with PyInstaller and run as a Windows service. PDFs are untrusted input. Processing must not block chat, must survive restarts, and must never leave partial results or duplicate chunks.

## Decision
- **PDF extraction with pypdfium2 (PDFium).** Apache-2.0/BSD-3, prebuilt wheels for Windows, macOS and Linux, good text quality, page-by-page text, bookmarks, and clear password and format errors. Markdown and TXT need no library: a small line-based Markdown block reader and a decoder (UTF-8, UTF-16 with BOM, otherwise Windows-1251) are enough.
- **Extraction runs in a child process** (`multiprocessing`, `spawn` on every platform) with a time limit (`LOCALMIND_PROCESSING_TIMEOUT_SECONDS`). A hang is stopped by killing the child, and a crash only ends the child. `multiprocessing.freeze_support()` is called at startup for frozen builds. Only the error type of an unexpected failure is reported, never its message, which may contain document text.
- **The `documents` table is the job queue.** `uploaded` means waiting. An in-process dispatcher claims documents atomically (`BEGIN IMMEDIATE`) and runs up to `LOCALMIND_PROCESSING_CONCURRENCY` jobs. There is no separate jobs table, and no Redis, Celery or other infrastructure.
- **A `generation` counter guards results.** Retry, reprocess and restart recovery increase it. A job saves its chunks and the `processed` status in one transaction, and only if the document is still `processing` in the job's generation. A late job of a reset or deleted document is discarded, so documents are never partially processed and chunks are never duplicated.
- **Recovery at startup:** documents left in `processing` are queued again, partial uploads in `documents/.incoming/` are removed, and folders without a database row are deleted. That sweep also finishes deletions that failed, for example because Windows still had the file open.
- **Uploads are streamed** through python-multipart straight into `documents/.incoming/`, being hashed and size-checked as they arrive. Nothing goes to the OS temp folder, and an oversized upload is stopped early. Stored names are generated (`{id}/original.ext`). Client file names are kept only as display metadata.
- **Cross-site protection:** multipart POST needs no CORS preflight, so `SameOriginMiddleware` rejects any state-changing `/api/` request whose `Origin` does not match its `Host`.
- **Chunking** is provider-independent and uses the conservative token estimate (`core/tokens.py`), with a target of 400 tokens, an overlap of 50 and a maximum of 512. Chunks never span sections. The configuration is stored with each document, so outdated chunks can be found later. Future embedding rows will reference `document_chunks.id` with `ON DELETE CASCADE`, so deleting or reprocessing a document invalidates its embeddings automatically.

## Alternatives considered
- **pypdf** (BSD-3, pure Python): a fallback. Its text quality is weaker and it is slower on real-world PDFs, and it needs `cryptography` for AES-encrypted files.
- **pdfminer.six / pdfplumber** (MIT): slower and pull in more dependencies.
- **PyMuPDF:** AGPL or a paid commercial license. **Rejected.**
- **Threads instead of a child process:** simpler, but a hang or crash in native PDF code would take down the server.
- **A separate jobs table:** adds state that has to be kept in sync with the document status, for no gain at this scale.

## Consequences
- Starting the child process costs about 0.1 s per document. That is negligible next to extraction.
- There is no memory limit on the child process, because address-space limits are unreliable on macOS and Windows. The upload size limit, the time limit and the concurrency limit bound resource use.
- Scanned PDFs (no text layer) fail with `ocr_required`. A PDF with some scanned pages keeps only the pages that have text, without warning.
- PDF paragraph and section detection is heuristic: vertical spacing, short lines, and bookmark titles matched on their page.
- The installer must ship PDFium's bundled license notices (see `docs/licenses.md`).
