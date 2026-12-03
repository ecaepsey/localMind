"""Document and chunk persistence. Every state change is one transaction.

Status changes that come from a processing job (`complete`, `fail`) only apply while the
document is still `processing` in the same generation. Retry, reprocess and delete increase
or remove the generation, so a job that finishes late cannot overwrite newer state or leave
duplicate chunks.
"""

import json
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime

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
    "created_at, updated_at, processed_at"
)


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
                    f"INSERT INTO documents ({_COLUMNS}) VALUES ({', '.join('?' * 17)})",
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
        return _document(row) if row else None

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
    ) -> tuple[list[Document], int]:
        """Newest first. `query` matches anywhere in the file name, ignoring case."""
        where, params = ["1 = 1"], []
        if query:
            where.append("instr(casefold(original_filename), ?) > 0")
            params.append(query.casefold())
        if status:
            where.append("status = ?")
            params.append(status)
        condition = " AND ".join(where)
        with self.db.transaction() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM documents WHERE {condition}", params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT {_COLUMNS} FROM documents WHERE {condition} "
                "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [_document(row) for row in rows], int(total)

    def stats(self) -> DocumentStats:
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT status, COUNT(*) FROM documents GROUP BY status").fetchall()
        counts = {row[0]: int(row[1]) for row in rows if row[0] in DOCUMENT_STATUSES}
        return DocumentStats(total=sum(counts.values()), **counts)

    def ids(self) -> set[str]:
        with self.db.transaction() as conn:
            return {row[0] for row in conn.execute("SELECT id FROM documents")}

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
