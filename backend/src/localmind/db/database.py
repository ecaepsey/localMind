"""SQLite access through the standard-library `sqlite3` module (see ADR 0005)."""

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from localmind.db.migrations import MIGRATIONS, Migration


class DatabaseError(Exception):
    """The database cannot be used (e.g. it was created by a newer LocalMind version)."""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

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
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """A short-lived connection inside one transaction; rolled back if the block raises."""
        conn = self._open()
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

    def _open(self) -> sqlite3.Connection:
        # autocommit=True: no implicit transactions; `transaction()` issues BEGIN/COMMIT itself.
        conn = sqlite3.connect(self.path, autocommit=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        # Unicode-aware case folding for searches (SQLite's own lower() is ASCII-only).
        conn.create_function("casefold", 1, _casefold, deterministic=True)
        return conn


def _casefold(value: str | None) -> str | None:
    return value.casefold() if isinstance(value, str) else value
