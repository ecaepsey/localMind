"""SQLite access through the standard-library `sqlite3` module (see ADR 0005).

The sqlite-vec extension (vector search, ADR 0007) is loaded into connections opened with
`transaction(vector=True)`. If it cannot be loaded (a Python built without extension
loading, or an unsupported platform), the rest of the database works and
`vector_search_error` says why.
"""

import logging
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from localmind.db.migrations import MIGRATIONS, Migration

logger = logging.getLogger(__name__)


class DatabaseError(Exception):
    """The database cannot be used (e.g. it was created by a newer LocalMind version)."""


class Database:
    def __init__(self, path: Path, *, load_vector_extension: bool = True) -> None:
        self.path = path
        self._load_vector = load_vector_extension
        self.vector_search_error: str | None = None if load_vector_extension else "disabled"

    @property
    def vector_search_available(self) -> bool:
        return self.vector_search_error is None

    def initialize(self, migrations: Sequence[Migration] = MIGRATIONS) -> list[int]:
        """Create the file if needed and apply pending migrations. Returns the versions applied."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._open()
        try:
            # Journal mode cannot change inside a transaction, so set it before any BEGIN.
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
            )
        finally:
            conn.close()

        if self._load_vector:
            probe = sqlite3.connect(":memory:")
            try:
                self._load_sqlite_vec(probe)
            finally:
                probe.close()

        known = max((m.version for m in migrations), default=0)
        if (current := self.schema_version()) > known:
            raise DatabaseError(
                f"Database schema version {current} is newer than this LocalMind supports "
                f"({known}). Upgrade LocalMind or restore a matching backup."
            )
        applied: list[int] = []
        for migration in sorted(migrations, key=lambda m: m.version):
            with self.transaction() as conn:
                done = conn.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = ?", (migration.version,)
                ).fetchone()
                if done:
                    continue
                conn.executescript(migration.sql)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                    (migration.version, migration.name, datetime.now(UTC).isoformat()),
                )
            applied.append(migration.version)
        return applied

    def schema_version(self) -> int:
        with self.transaction() as conn:
            row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
        return int(row[0])

    @contextmanager
    def transaction(self, *, vector: bool = False) -> Iterator[sqlite3.Connection]:
        """A short-lived connection inside one transaction; rolled back if the block raises.

        `vector=True` loads sqlite-vec (about 3 ms); raises `DatabaseError` if unavailable.
        """
        conn = self._open(vector=vector)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """A short-lived connection outside a transaction, for statements that cannot run
        inside one (VACUUM)."""
        conn = self._open()
        try:
            yield conn
        finally:
            conn.close()

    def _open(self, *, vector: bool = False) -> sqlite3.Connection:
        # autocommit=True: no implicit transactions; `transaction()` issues BEGIN/COMMIT itself.
        conn = sqlite3.connect(self.path, autocommit=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if vector and (self.vector_search_error is not None or not self._load_sqlite_vec(conn)):
            conn.close()
            raise DatabaseError(f"Vector search is unavailable: {self.vector_search_error}")
        # Unicode-aware case folding for searches (SQLite's own lower() is ASCII-only).
        conn.create_function("casefold", 1, _casefold, deterministic=True)
        return conn

    def _load_sqlite_vec(self, conn: sqlite3.Connection) -> bool:
        try:
            import sqlite_vec

            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
        except (ImportError, AttributeError, sqlite3.Error, OSError) as exc:
            self.vector_search_error = f"{type(exc).__name__}: {exc}"
            logger.warning("Vector search is unavailable: %s", self.vector_search_error)
            return False
        return True


def _casefold(value: str | None) -> str | None:
    return value.casefold() if isinstance(value, str) else value
