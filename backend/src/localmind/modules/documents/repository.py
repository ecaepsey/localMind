"""Document and chunk persistence. Every state change is one transaction.

Status changes that come from a processing job (`complete`, `fail`) only apply while the
document is still `processing` in the same generation. Retry, reprocess and delete increase
or remove the generation, so a job that finishes late cannot overwrite newer state or leave
duplicate chunks.
"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import NamedTuple

from localmind.db import Database
from localmind.modules.documents.chunking import Chunk
from localmind.modules.documents.models import (
    DOCUMENT_STATUSES,
    Document,
    DocumentStats,
    DocumentStatus,
    StoredChunk,
)

_COLUMNS = (
    "id, original_filename, storage_path, mime_type, file_size, checksum, status, page_count, "
    "chunk_count, error_code, error_message, text_preview, chunking_config, generation, "
    "created_at, updated_at, processed_at, enabled"
)
# Documents whose processing was cancelled are failed with this code, so retry works as usual.
CANCELLED = "cancelled"


class DocumentFilter(NamedTuple):
    query: str = ""
    status: DocumentStatus | None = None
    enabled: bool | None = None
    # A collection id, or NO_COLLECTION for documents in no collection.
    collection_id: str | None = None


NO_COLLECTION = "none"


class DuplicateDocumentError(Exception):
    def __init__(self, existing: Document) -> None:
        super().__init__(existing.id)
        self.existing = existing


class DocumentRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, document: Document) -> Document:
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    f"INSERT INTO documents ({_COLUMNS}) VALUES ({', '.join('?' * 18)})",
                    _document_values(document),
                )
        except sqlite3.IntegrityError:
            existing = self.get_by_checksum(document.checksum)
            if existing is None:
                raise
            raise DuplicateDocumentError(existing) from None
        return document

    def get(self, document_id: str) -> Document | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
            return _with_collections(conn, [_document(row)])[0] if row else None

    def get_by_checksum(self, checksum: str) -> Document | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE checksum = ?", (checksum,)
            ).fetchone()
        return _document(row) if row else None

    def list_documents(
        self,
        *,
        query: str = "",
        status: DocumentStatus | None = None,
        offset: int = 0,
        limit: int = 50,
        enabled: bool | None = None,
        collection_id: str | None = None,
    ) -> tuple[list[Document], int]:
        """Newest first. `query` matches anywhere in the file name, ignoring case."""
        where, params = _filter(DocumentFilter(query, status, enabled, collection_id))
        with self.db.transaction() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM documents WHERE {where}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE {where} "
                "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
            return _with_collections(conn, [_document(row) for row in rows]), int(total)

    def matching_ids(self, document_filter: DocumentFilter, limit: int) -> list[str]:
        """Ids of every document matching the filter (for "select all" bulk actions)."""
        where, params = _filter(document_filter)
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"SELECT id FROM documents WHERE {where} ORDER BY created_at DESC, id DESC LIMIT ?",
                [*params, limit],
            ).fetchall()
        return [row[0] for row in rows]

    def stats(self) -> DocumentStats:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT status, COUNT(*) FROM documents GROUP BY status").fetchall()
            disabled, total_bytes = conn.execute(
                "SELECT COUNT(*) FILTER (WHERE enabled = 0), COALESCE(SUM(file_size), 0) "
                "FROM documents"
            ).fetchone()
        counts = {row[0]: int(row[1]) for row in rows if row[0] in DOCUMENT_STATUSES}
        return DocumentStats(
            total=sum(counts.values()),
            disabled=int(disabled),
            total_bytes=int(total_bytes),
            **counts,
        )

    def ids(self) -> set[str]:
        with self.db.transaction() as conn:
            return {row[0] for row in conn.execute("SELECT id FROM documents")}

    def storage_paths(self) -> list[tuple[str, str]]:
        """(id, stored file path) of every document."""
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT id, storage_path FROM documents ORDER BY id").fetchall()
        return [(row[0], row[1]) for row in rows]

    def names(self, document_ids: Sequence[str]) -> dict[str, str]:
        if not document_ids:
            return {}
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id, original_filename FROM documents "
                f"WHERE id IN ({', '.join('?' * len(document_ids))})",
                list(document_ids),
            ).fetchall()
        return {row[0]: row[1] for row in rows}

    def claim_next(self) -> Document | None:
        """Atomically move the oldest waiting document to `processing` and return it."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id FROM documents WHERE status = 'uploaded' ORDER BY created_at, id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE documents SET status = 'processing', updated_at = ? WHERE id = ?",
                (_now(), row[0]),
            )
            claimed = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE id = ?", (row[0],)
            ).fetchone()
        return _document(claimed)

    def unclaim(self, document_id: str, generation: int) -> None:
        """Return a claimed document that was not started to the queue."""
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE documents SET status = 'uploaded', updated_at = ? "
                "WHERE id = ? AND status = 'processing' AND generation = ?",
                (_now(), document_id, generation),
            )

    def complete(
        self,
        document_id: str,
        generation: int,
        *,
        chunks: Sequence[Chunk],
        page_count: int | None,
        text_preview: str,
        chunking_config: str,
    ) -> bool:
        """Replace the chunks and mark the document processed, all or nothing."""
        now = _now()
        with self.db.transaction() as conn:
            if not _is_current_job(conn, document_id, generation):
                return False
            conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
            conn.executemany(
                "INSERT INTO document_chunks (document_id, chunk_index, content, token_count, "
                "page_start, page_end, section_title, section_path, content_checksum, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        document_id,
                        chunk.index,
                        chunk.content,
                        chunk.token_count,
                        chunk.page_start,
                        chunk.page_end,
                        chunk.section_title,
                        json.dumps(chunk.section_path, ensure_ascii=False),
                        chunk.content_checksum,
                        now,
                    )
                    for chunk in chunks
                ],
            )
            conn.execute(
                "UPDATE documents SET status = 'processed', chunk_count = ?, page_count = ?, "
                "text_preview = ?, chunking_config = ?, error_code = NULL, "
                "error_message = NULL, processed_at = ?, updated_at = ? WHERE id = ?",
                (len(chunks), page_count, text_preview, chunking_config, now, now, document_id),
            )
        return True

    def fail(self, document_id: str, generation: int, code: str, message: str) -> bool:
        with self.db.transaction() as conn:
            if not _is_current_job(conn, document_id, generation):
                return False
            conn.execute(
                "UPDATE documents SET status = 'failed', error_code = ?, error_message = ?, "
                "updated_at = ? WHERE id = ?",
                (code, message, _now(), document_id),
            )
        return True

    def reset(
        self, document_id: str, allowed: Sequence[DocumentStatus]
    ) -> tuple[Document | None, bool]:
        """Queue a document again with its chunks removed and a new generation.

        Returns (document, reset): the document is None if it does not exist; `reset` is
        False if its status is not in `allowed` (nothing changed).
        """
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
            if row is None:
                return None, False
            if row["status"] not in allowed:
                return _document(row), False
            conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
            conn.execute(
                "UPDATE documents SET status = 'uploaded', generation = generation + 1, "
                "chunk_count = 0, page_count = NULL, text_preview = '', chunking_config = NULL, "
                "error_code = NULL, error_message = NULL, processed_at = NULL, updated_at = ? "
                "WHERE id = ?",
                (_now(), document_id),
            )
            updated = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
        return _document(updated), True

    def rename(self, document_id: str, filename: str) -> Document | None:
        """Change the display name only: names are not part of chunks or embeddings."""
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE documents SET original_filename = ?, updated_at = ? WHERE id = ?",
                (filename, _now(), document_id),
            )
        return self.get(document_id)

    def set_enabled(self, document_ids: Sequence[str], enabled: bool) -> int:
        with self.db.transaction() as conn:
            cursor = conn.executemany(
                "UPDATE documents SET enabled = ?, updated_at = ? WHERE id = ? AND enabled != ?",
                [(int(enabled), _now(), i, int(enabled)) for i in document_ids],
            )
        return cursor.rowcount

    def replace_file(
        self,
        document_id: str,
        *,
        filename: str,
        storage_path: str,
        mime_type: str,
        file_size: int,
        checksum: str,
    ) -> tuple[Document | None, str | None]:
        """Point the document at a new original and queue it again, keeping its id, collections
        and enabled flag. Returns (document, previous storage path); the document is None if
        it does not exist. Raises DuplicateDocumentError if another document has the file."""
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
            if row is None:
                return None, None
            other = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE checksum = ? AND id != ?",
                (checksum, document_id),
            ).fetchone()
            if other is not None:
                raise DuplicateDocumentError(_document(other))
            conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
            conn.execute(
                "UPDATE documents SET original_filename = ?, storage_path = ?, mime_type = ?, "
                "file_size = ?, checksum = ?, status = 'uploaded', generation = generation + 1, "
                "chunk_count = 0, page_count = NULL, text_preview = '', chunking_config = NULL, "
                "error_code = NULL, error_message = NULL, processed_at = NULL, updated_at = ? "
                "WHERE id = ?",
                (filename, storage_path, mime_type, file_size, checksum, _now(), document_id),
            )
        return self.get(document_id), row["storage_path"]

    def cancel(self, document_id: str) -> tuple[Document | None, bool]:
        """Stop waiting or running processing: the document fails with `cancelled` and a new
        generation (a running job's late result is discarded). Returns (document, cancelled)."""
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE documents SET status = 'failed', generation = generation + 1, "
                "error_code = ?, error_message = ?, updated_at = ? "
                "WHERE id = ? AND status IN ('uploaded', 'processing')",
                (CANCELLED, "Processing was cancelled.", _now(), document_id),
            )
        return self.get(document_id), cursor.rowcount == 1

    def requeue_interrupted(self) -> int:
        """At startup: jobs that were running when the app stopped go back to the queue."""
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE documents SET status = 'uploaded', generation = generation + 1, "
                "updated_at = ? WHERE status = 'processing'",
                (_now(),),
            )
        return cursor.rowcount

    def delete(self, document_id: str) -> Document | None:
        """Delete the document and, through the foreign key, its chunks."""
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
            if row is None:
                return None
            conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
        return _document(row)

    def chunks(
        self, document_id: str, *, offset: int = 0, limit: int = 50
    ) -> tuple[list[StoredChunk], int]:
        with self.db.transaction() as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM document_chunks WHERE document_id = ?", (document_id,)
            ).fetchone()[0]
            rows = conn.execute(
                "SELECT id, document_id, chunk_index, content, token_count, page_start, "
                "page_end, section_title, section_path, content_checksum, created_at "
                "FROM document_chunks WHERE document_id = ? ORDER BY chunk_index "
                "LIMIT ? OFFSET ?",
                (document_id, limit, offset),
            ).fetchall()
        return [_chunk(row) for row in rows], int(total)


def _filter(f: DocumentFilter) -> tuple[str, list[object]]:
    where: list[str] = ["1 = 1"]
    params: list[object] = []
    if f.query:
        where.append("instr(casefold(original_filename), ?) > 0")
        params.append(f.query.casefold())
    if f.status:
        where.append("status = ?")
        params.append(f.status)
    if f.enabled is not None:
        where.append("enabled = ?")
        params.append(int(f.enabled))
    if f.collection_id == NO_COLLECTION:
        where.append("id NOT IN (SELECT document_id FROM document_collections)")
    elif f.collection_id:
        where.append("id IN (SELECT document_id FROM document_collections WHERE collection_id = ?)")
        params.append(f.collection_id)
    return " AND ".join(where), params


def _with_collections(conn: sqlite3.Connection, documents: list[Document]) -> list[Document]:
    if not documents:
        return documents
    ids = [d.id for d in documents]
    rows = conn.execute(
        "SELECT document_id, collection_id FROM document_collections "
        f"WHERE document_id IN ({', '.join('?' * len(ids))}) ORDER BY collection_id",
        ids,
    ).fetchall()
    memberships: dict[str, list[str]] = {}
    for document_id, collection_id in rows:
        memberships.setdefault(document_id, []).append(collection_id)
    return [replace(d, collection_ids=tuple(memberships.get(d.id, ()))) for d in documents]


def _is_current_job(conn: sqlite3.Connection, document_id: str, generation: int) -> bool:
    row = conn.execute(
        "SELECT 1 FROM documents WHERE id = ? AND status = 'processing' AND generation = ?",
        (document_id, generation),
    ).fetchone()
    return row is not None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _document_values(d: Document) -> tuple[object, ...]:
    return (
        d.id,
        d.original_filename,
        d.storage_path,
        d.mime_type,
        d.file_size,
        d.checksum,
        d.status,
        d.page_count,
        d.chunk_count,
        d.error_code,
        d.error_message,
        d.text_preview,
        d.chunking_config,
        d.generation,
        d.created_at.isoformat(),
        d.updated_at.isoformat(),
        d.processed_at.isoformat() if d.processed_at else None,
        int(d.enabled),
    )


def _document(row: sqlite3.Row) -> Document:
    return Document(
        id=row["id"],
        original_filename=row["original_filename"],
        storage_path=row["storage_path"],
        mime_type=row["mime_type"],
        file_size=row["file_size"],
        checksum=row["checksum"],
        status=row["status"],
        page_count=row["page_count"],
        chunk_count=row["chunk_count"],
        error_code=row["error_code"],
        error_message=row["error_message"],
        text_preview=row["text_preview"],
        chunking_config=row["chunking_config"],
        generation=row["generation"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        processed_at=_time(row["processed_at"]),
        enabled=bool(row["enabled"]),
    )


def _chunk(row: sqlite3.Row) -> StoredChunk:
    return StoredChunk(
        id=row["id"],
        document_id=row["document_id"],
        chunk_index=row["chunk_index"],
        content=row["content"],
        token_count=row["token_count"],
        page_start=row["page_start"],
        page_end=row["page_end"],
        section_title=row["section_title"],
        section_path=tuple(json.loads(row["section_path"])),
        content_checksum=row["content_checksum"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )
