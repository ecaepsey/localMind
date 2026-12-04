"""Persistence for embedding indexes, embeddings and indexing failures (ADR 0007).

Each index has a sqlite-vec table `vec_<id>` (cosine distance) holding the same vectors as
`chunk_embeddings.vector`, under the same row id. Searches join back through
`chunk_embeddings` → `document_chunks` (by content checksum) → `documents`, so a vector whose
chunk was deleted or reprocessed away can never be returned, even before it is pruned.
"""

import math
import sqlite3
from array import array
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from localmind.db import Database, DatabaseError
from localmind.modules.knowledge.models import (
    DocumentProgress,
    EmbeddingIndex,
    IndexingFailure,
    PendingChunk,
)

_INDEX_COLUMNS = "id, model_name, model_digest, dimension, status, created_at, activated_at"


class IncompatibleVectorError(ValueError):
    """A vector does not match the dimension of the index it is meant for."""


def vector_table(index_id: int) -> str:
    return f"vec_{int(index_id)}"


def encode_vector(vector: Sequence[float], dimension: int) -> bytes:
    """Unit-length float32 bytes; cosine similarity is then a dot product."""
    if len(vector) != dimension:
        raise IncompatibleVectorError(
            f"Vector has {len(vector)} dimensions; the index expects {dimension}"
        )
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0 or not math.isfinite(norm):
        raise IncompatibleVectorError("Vector has no direction (all zeros) or invalid values")
    return array("f", (x / norm for x in vector)).tobytes()


class IndexStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    # Indexes

    def active(self) -> EmbeddingIndex | None:
        return self._index_where("status = 'active'")

    def building(self) -> EmbeddingIndex | None:
        return self._index_where("status = 'building'")

    def get(self, index_id: int) -> EmbeddingIndex | None:
        return self._index_where("id = ?", index_id)

    def create(self, model_name: str, model_digest: str, dimension: int) -> EmbeddingIndex:
        """A new index, active at once if there is none yet, else building."""
        now = _now()
        with self.db.transaction(vector=True) as conn:
            has_active = conn.execute(
                "SELECT 1 FROM embedding_indexes WHERE status = 'active'"
            ).fetchone()
            status = "building" if has_active else "active"
            cursor = conn.execute(
                "INSERT INTO embedding_indexes (model_name, model_digest, dimension, status, "
                "created_at, activated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (model_name, model_digest, dimension, status, now, None if has_active else now),
            )
            index_id = int(cursor.lastrowid or 0)
            conn.execute(
                f"CREATE VIRTUAL TABLE {vector_table(index_id)} USING vec0("
                f"embedding float[{int(dimension)}] distance_metric=cosine)"
            )
        index = self.get(index_id)
        assert index is not None
        return index

    def activate(self, index_id: int) -> None:
        """Make a complete building index active; the previous active index is removed."""
        with self.db.transaction(vector=True) as conn:
            old = conn.execute(
                "SELECT id FROM embedding_indexes WHERE status = 'active'"
            ).fetchall()
            conn.execute("UPDATE embedding_indexes SET status = 'retired' WHERE status = 'active'")
            conn.execute(
                "UPDATE embedding_indexes SET status = 'active', activated_at = ? "
                "WHERE id = ? AND status = 'building'",
                (_now(), index_id),
            )
            for row in old:
                _drop(conn, int(row[0]))

    def discard(self, index_id: int) -> None:
        with self.db.transaction(vector=True) as conn:
            _drop(conn, index_id)

    # Embeddings

    def add_embeddings(
        self, index: EmbeddingIndex, items: Iterable[tuple[str, Sequence[float]]]
    ) -> int:
        """Store embeddings by content checksum; existing ones are kept. Returns the number
        added. Raises `IncompatibleVectorError` (nothing stored) on a wrong dimension."""
        encoded = [(checksum, encode_vector(v, index.dimension)) for checksum, v in items]
        added = 0
        now = _now()
        with self.db.transaction(vector=True) as conn:
            if not _index_exists(conn, index.id):
                return 0
            for checksum, blob in encoded:
                cursor = conn.execute(
                    "INSERT INTO chunk_embeddings (index_id, content_checksum, vector, created_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT (index_id, content_checksum) DO NOTHING",
                    (index.id, checksum, blob, now),
                )
                if cursor.rowcount:
                    conn.execute(
                        f"INSERT INTO {vector_table(index.id)} (rowid, embedding) VALUES (?, ?)",
                        (cursor.lastrowid, blob),
                    )
                    added += 1
        return added

    def nearest(
        self, index: EmbeddingIndex, vector: Sequence[float], k: int
    ) -> list[tuple[int, float]]:
        """(embedding id, cosine distance) of the `k` nearest embeddings, nearest first."""
        blob = encode_vector(vector, index.dimension)
        with self.db.transaction(vector=True) as conn:
            rows = conn.execute(
                f"SELECT rowid, distance FROM {vector_table(index.id)} "
                "WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (blob, k),
            ).fetchall()
        # Equal distances are ordered by id so results are deterministic.
        return sorted(((int(row[0]), float(row[1])) for row in rows), key=lambda r: (r[1], r[0]))

    def pending_chunks(self, index_id: int, document_id: str, limit: int) -> list[PendingChunk]:
        """Distinct chunk texts of the document that have no embedding yet, in order."""
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT c.content_checksum, MIN(c.chunk_index) AS first, c.content "
                "FROM document_chunks c "
                "LEFT JOIN chunk_embeddings e "
                "  ON e.index_id = ? AND e.content_checksum = c.content_checksum "
                "WHERE c.document_id = ? AND e.id IS NULL "
                "GROUP BY c.content_checksum ORDER BY first LIMIT ?",
                (index_id, document_id, limit),
            ).fetchall()
        return [PendingChunk(row[0], row[2]) for row in rows]

    def next_document(self, index_id: int) -> str | None:
        """The oldest processed document with chunks missing from the index, skipping
        documents whose indexing failed (until retried)."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT d.id FROM documents d "
                "WHERE d.status = 'processed' "
                "AND NOT EXISTS (SELECT 1 FROM indexing_failures f "
                "                WHERE f.document_id = d.id AND f.index_id = ?) "
                "AND EXISTS (SELECT 1 FROM document_chunks c "
                "            LEFT JOIN chunk_embeddings e "
                "              ON e.index_id = ? AND e.content_checksum = c.content_checksum "
                "            WHERE c.document_id = d.id AND e.id IS NULL) "
                "ORDER BY d.created_at, d.id LIMIT 1",
                (index_id, index_id),
            ).fetchone()
        return str(row[0]) if row else None

    def progress(self, index_id: int) -> dict[str, DocumentProgress]:
        """Indexed and total chunks of every processed document."""
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT c.document_id, COUNT(*), COUNT(e.id) FROM document_chunks c "
                "JOIN documents d ON d.id = c.document_id AND d.status = 'processed' "
                "LEFT JOIN chunk_embeddings e "
                "  ON e.index_id = ? AND e.content_checksum = c.content_checksum "
                "GROUP BY c.document_id",
                (index_id,),
            ).fetchall()
        return {row[0]: DocumentProgress(row[0], int(row[1]), int(row[2])) for row in rows}

    def has_unindexed(self, index_id: int) -> bool:
        """Whether any chunk of a processed document lacks an embedding in the index."""
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT 1 FROM document_chunks c "
                "JOIN documents d ON d.id = c.document_id AND d.status = 'processed' "
                "WHERE NOT EXISTS (SELECT 1 FROM chunk_embeddings e "
                "  WHERE e.index_id = ? AND e.content_checksum = c.content_checksum) LIMIT 1",
                (index_id,),
            ).fetchone()
        return row is not None

    def embedding_count(self, index_id: int) -> int:
        with self.db.transaction() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM chunk_embeddings WHERE index_id = ?", (index_id,)
                ).fetchone()[0]
            )

    def prune(self, index_id: int) -> int:
        """Remove embeddings no current chunk uses (after deletes and reprocessing)."""
        with self.db.transaction(vector=True) as conn:
            orphans = [
                int(row[0])
                for row in conn.execute(
                    "SELECT e.id FROM chunk_embeddings e WHERE e.index_id = ? AND NOT EXISTS "
                    "(SELECT 1 FROM document_chunks c "
                    " WHERE c.content_checksum = e.content_checksum)",
                    (index_id,),
                )
            ]
            for embedding_id in orphans:
                conn.execute(
                    f"DELETE FROM {vector_table(index_id)} WHERE rowid = ?", (embedding_id,)
                )
                conn.execute("DELETE FROM chunk_embeddings WHERE id = ?", (embedding_id,))
        return len(orphans)

    def rebuild_vector_table(self, index: EmbeddingIndex) -> int:
        """Recreate `vec_<id>` from the stored vectors (e.g. after it was lost)."""
        with self.db.transaction(vector=True) as conn:
            table = vector_table(index.id)
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute(
                f"CREATE VIRTUAL TABLE {table} USING vec0("
                f"embedding float[{int(index.dimension)}] distance_metric=cosine)"
            )
            rows = conn.execute(
                "SELECT id, vector FROM chunk_embeddings WHERE index_id = ?", (index.id,)
            ).fetchall()
            conn.executemany(f"INSERT INTO {table} (rowid, embedding) VALUES (?, ?)", rows)
        return len(rows)

    def vector_row_count(self, index: EmbeddingIndex) -> int | None:
        """Rows in `vec_<id>`; None if the table is missing or vector search is unavailable."""
        try:
            with self.db.transaction(vector=True) as conn:
                return int(
                    conn.execute(f"SELECT COUNT(*) FROM {vector_table(index.id)}").fetchone()[0]
                )
        except (DatabaseError, sqlite3.Error):
            return None

    def keyword_index_gaps(self) -> tuple[int, int]:
        """(chunks missing from the keyword index, keyword rows without a chunk)."""
        with self.db.transaction() as conn:
            missing = conn.execute(
                "SELECT COUNT(*) FROM document_chunks c "
                "WHERE NOT EXISTS (SELECT 1 FROM chunk_search s WHERE s.rowid = c.id)"
            ).fetchone()[0]
            extra = conn.execute(
                "SELECT COUNT(*) FROM chunk_search s "
                "WHERE NOT EXISTS (SELECT 1 FROM document_chunks c WHERE c.id = s.rowid)"
            ).fetchone()[0]
        return int(missing), int(extra)

    def rebuild_keyword_index(self) -> int:
        """Rebuild the keyword index from the chunks (same content as the triggers write)."""
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM chunk_search")
            conn.execute(
                "INSERT INTO chunk_search (rowid, content, section) "
                "SELECT id, content, (SELECT COALESCE(group_concat(value, ' / '), '') "
                "FROM json_each(section_path)) FROM document_chunks"
            )
            return int(conn.execute("SELECT COUNT(*) FROM chunk_search").fetchone()[0])

    # Failures

    def record_failure(self, document_id: str, index_id: int, code: str, message: str) -> None:
        with self.db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone():
                return
            conn.execute(
                "INSERT INTO indexing_failures (document_id, index_id, error_code, error_message, "
                "attempts, updated_at) VALUES (?, ?, ?, ?, 1, ?) "
                "ON CONFLICT (document_id, index_id) DO UPDATE SET "
                "error_code = excluded.error_code, error_message = excluded.error_message, "
                "attempts = attempts + 1, updated_at = excluded.updated_at",
                (document_id, index_id, code, message, _now()),
            )

    def clear_failures(self, document_id: str | None = None) -> int:
        with self.db.transaction() as conn:
            if document_id is None:
                cursor = conn.execute("DELETE FROM indexing_failures")
            else:
                cursor = conn.execute(
                    "DELETE FROM indexing_failures WHERE document_id = ?", (document_id,)
                )
        return cursor.rowcount

    def failures(self, index_id: int) -> dict[str, IndexingFailure]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT document_id, index_id, error_code, error_message, attempts "
                "FROM indexing_failures WHERE index_id = ?",
                (index_id,),
            ).fetchall()
        return {
            row[0]: IndexingFailure(row[0], int(row[1]), row[2], row[3], int(row[4]))
            for row in rows
        }

    def _index_where(self, condition: str, *params: object) -> EmbeddingIndex | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_INDEX_COLUMNS} FROM embedding_indexes WHERE {condition}", params
            ).fetchone()
        return _index(row) if row else None


def _drop(conn: sqlite3.Connection, index_id: int) -> None:
    conn.execute(f"DROP TABLE IF EXISTS {vector_table(index_id)}")
    conn.execute("DELETE FROM embedding_indexes WHERE id = ?", (index_id,))


def _index_exists(conn: sqlite3.Connection, index_id: int) -> bool:
    return (
        conn.execute("SELECT 1 FROM embedding_indexes WHERE id = ?", (index_id,)).fetchone()
        is not None
    )


def _index(row: sqlite3.Row) -> EmbeddingIndex:
    return EmbeddingIndex(
        id=int(row["id"]),
        model_name=row["model_name"],
        model_digest=row["model_digest"],
        dimension=int(row["dimension"]),
        status=row["status"],
        created_at=datetime.fromisoformat(row["created_at"]),
        activated_at=datetime.fromisoformat(row["activated_at"]) if row["activated_at"] else None,
    )


def _now() -> str:
    return datetime.now(UTC).isoformat()
