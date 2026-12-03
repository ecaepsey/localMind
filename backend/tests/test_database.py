import sqlite3
from pathlib import Path

import pytest

from localmind.core.config import Settings, default_data_dir
from localmind.db import Database, DatabaseError
from localmind.db.migrations import MIGRATIONS, Migration


def tables(db: Database) -> set[str]:
    with db.transaction() as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {row["name"] for row in rows}


def test_migration_versions_are_sequential() -> None:
    assert [m.version for m in MIGRATIONS] == list(range(1, len(MIGRATIONS) + 1))


def test_initialize_creates_file_and_applies_all_migrations(tmp_path: Path) -> None:
    db = Database(tmp_path / "nested" / "localmind.db")
    assert db.initialize() == [m.version for m in MIGRATIONS]
    assert db.path.is_file()
    assert db.schema_version() == len(MIGRATIONS)
    assert {
        "schema_migrations",
        "business_profile",
        "assistant_config",
        "documents",
        "document_chunks",
    } <= tables(db)


def test_initialize_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "localmind.db")
    db.initialize()
    assert db.initialize() == []
    assert Database(db.path).initialize() == []


def test_only_pending_migrations_run(tmp_path: Path) -> None:
    db = Database(tmp_path / "localmind.db")
    first = Migration(1, "one", "CREATE TABLE a (x INTEGER);")
    second = Migration(2, "two", "CREATE TABLE b (x INTEGER);")
    assert db.initialize([first]) == [1]
    assert db.initialize([first, second]) == [2]
    assert {"a", "b"} <= tables(db)


def test_failed_migration_rolls_back_completely(tmp_path: Path) -> None:
    db = Database(tmp_path / "localmind.db")
    good = Migration(1, "good", "CREATE TABLE a (x INTEGER);")
    bad = Migration(2, "bad", "CREATE TABLE b (x INTEGER); INSERT INTO missing VALUES (1);")
    with pytest.raises(sqlite3.OperationalError):
        db.initialize([good, bad])
    assert db.schema_version() == 1
    assert "a" in tables(db)
    assert "b" not in tables(db)


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    db = Database(tmp_path / "localmind.db")
    db.initialize([Migration(1, "one", "SELECT 1;"), Migration(2, "two", "SELECT 1;")])
    with pytest.raises(DatabaseError, match="newer"):
        db.initialize([Migration(1, "one", "SELECT 1;")])


def test_transaction_rolls_back_on_error(tmp_path: Path) -> None:
    db = Database(tmp_path / "localmind.db")
    db.initialize([Migration(1, "one", "CREATE TABLE a (x INTEGER);")])
    with pytest.raises(RuntimeError), db.transaction() as conn:
        conn.execute("INSERT INTO a VALUES (1)")
        raise RuntimeError("boom")
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM a").fetchone()[0] == 0


def test_data_survives_reopening(tmp_path: Path) -> None:
    path = tmp_path / "localmind.db"
    first = Database(path)
    first.initialize([Migration(1, "one", "CREATE TABLE a (x INTEGER);")])
    with first.transaction() as conn:
        conn.execute("INSERT INTO a VALUES (42)")
    with Database(path).transaction() as conn:
        assert conn.execute("SELECT x FROM a").fetchone()[0] == 42


def test_data_dir_setting_overrides_default(tmp_path: Path) -> None:
    assert Settings(_env_file=None, data_dir=tmp_path).resolved_data_dir() == tmp_path
    assert Settings(_env_file=None).resolved_data_dir() == default_data_dir()
    assert default_data_dir().is_absolute()
