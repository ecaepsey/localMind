"""Collections and document membership. Names are unique ignoring case."""

import sqlite3
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from localmind.db import Database
from localmind.modules.collections.models import Collection

_SELECT = (
    "SELECT c.id, c.name, c.description, c.created_at, c.updated_at, "
    "(SELECT COUNT(*) FROM document_collections m WHERE m.collection_id = c.id) AS documents, "
    "(SELECT COUNT(*) FROM document_collections m JOIN documents d ON d.id = m.document_id "
    " WHERE m.collection_id = c.id AND d.status = 'processed' AND d.enabled = 1) AS ready, "
    "(SELECT COUNT(*) FROM assistant_collections a JOIN assistant_config s "
    " ON s.id = a.assistant_id AND s.all_collections = 0 "
    " WHERE a.collection_id = c.id) AS assistants "
    "FROM collections c"
)


class DuplicateCollectionError(Exception):
    pass


class CollectionRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def list_collections(self) -> list[Collection]:
        with self.db.transaction() as conn:
            rows = conn.execute(f"{_SELECT} ORDER BY casefold(c.name), c.id").fetchall()
        return [_collection(row) for row in rows]

    def get(self, collection_id: str) -> Collection | None:
        with self.db.transaction() as conn:
            row = conn.execute(f"{_SELECT} WHERE c.id = ?", (collection_id,)).fetchone()
        return _collection(row) if row else None

    def existing_ids(self, collection_ids: Sequence[str]) -> set[str]:
        if not collection_ids:
            return set()
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"SELECT id FROM collections WHERE id IN ({', '.join('?' * len(collection_ids))})",
                list(collection_ids),
            ).fetchall()
        return {row[0] for row in rows}

    def create(self, name: str, description: str) -> Collection:
        collection_id = uuid.uuid4().hex
        now = _now()
        with self.db.transaction() as conn:
            _ensure_unique(conn, name, None)
            conn.execute(
                "INSERT INTO collections (id, name, description, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (collection_id, name, description, now, now),
            )
        created = self.get(collection_id)
        assert created is not None
        return created

    def update(self, collection_id: str, name: str, description: str) -> Collection | None:
        with self.db.transaction() as conn:
            _ensure_unique(conn, name, collection_id)
            conn.execute(
                "UPDATE collections SET name = ?, description = ?, updated_at = ? WHERE id = ?",
                (name, description, _now(), collection_id),
            )
        return self.get(collection_id)

    def delete(self, collection_id: str) -> bool:
        """Delete the collection; its documents stay, only the grouping is removed."""
        with self.db.transaction() as conn:
            cursor = conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))
        return cursor.rowcount == 1

    def add_documents(self, collection_id: str, document_ids: Sequence[str]) -> int:
        """Add existing documents to the collection; returns how many were newly added."""
        with self.db.transaction() as conn:
            cursor = conn.executemany(
                "INSERT OR IGNORE INTO document_collections (collection_id, document_id) "
                "SELECT ?, id FROM documents WHERE id = ?",
                [(collection_id, i) for i in document_ids],
            )
        return cursor.rowcount

    def remove_documents(self, collection_id: str, document_ids: Sequence[str]) -> int:
        with self.db.transaction() as conn:
            cursor = conn.executemany(
                "DELETE FROM document_collections WHERE collection_id = ? AND document_id = ?",
                [(collection_id, i) for i in document_ids],
            )
        return cursor.rowcount

    def set_document_collections(self, document_id: str, collection_ids: Sequence[str]) -> None:
        """Make the document a member of exactly these (existing) collections."""
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM document_collections WHERE document_id = ?", (document_id,))
            conn.executemany(
                "INSERT INTO document_collections (collection_id, document_id) "
                "SELECT id, ? FROM collections WHERE id = ?",
                [(document_id, i) for i in dict.fromkeys(collection_ids)],
            )


def _ensure_unique(conn: sqlite3.Connection, name: str, own_id: str | None) -> None:
    row = conn.execute(
        "SELECT 1 FROM collections WHERE casefold(name) = ? AND id IS NOT ?",
        (name.casefold(), own_id),
    ).fetchone()
    if row is not None:
        raise DuplicateCollectionError(name)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _collection(row: sqlite3.Row) -> Collection:
    return Collection(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        document_count=int(row["documents"]),
        ready_count=int(row["ready"]),
        assistant_count=int(row["assistants"]),
    )
