import sqlite3
from pathlib import Path

import pytest

from localmind.db import Database, DatabaseError
from localmind.db.migrations import MIGRATIONS
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.store import IncompatibleVectorError, IndexStore, vector_table
from localmind.providers.fake_embeddings import fake_vector
from tests.knowledge_helpers import add_document

DIM = 16


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "localmind.db")
    database.initialize()
    return database


@pytest.fixture
def store(db: Database) -> IndexStore:
    return IndexStore(db)


@pytest.fixture
def repo(db: Database) -> DocumentRepository:
    return DocumentRepository(db)


def vec(text: str) -> list[float]:
    return fake_vector(text, DIM)


def tables(db: Database) -> set[str]:
    with db.transaction() as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_vector_extension_loads(db: Database) -> None:
    assert db.vector_search_available
    with db.transaction(vector=True) as conn:
        assert conn.execute("SELECT vec_version()").fetchone()[0].startswith("v0.1")


def test_vector_search_can_be_unavailable(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db", load_vector_extension=False)
    db.initialize()
    with (
        pytest.raises(DatabaseError, match="Vector search is unavailable"),
        db.transaction(vector=True),
    ):
        pass
    with db.transaction() as conn:  # everything else works
        conn.execute("SELECT COUNT(*) FROM documents").fetchone()


def test_first_index_is_active_and_later_ones_build(store: IndexStore, db: Database) -> None:
    first = store.create("bge-m3", "sha256:a", DIM)
    assert (first.status, first.dimension) == ("active", DIM)
    assert first.activated_at is not None
    second = store.create("other", "sha256:b", 8)
    assert second.status == "building"
    assert store.active() == first and store.building() == second
    assert {vector_table(first.id), vector_table(second.id)} <= tables(db)
    with pytest.raises(sqlite3.IntegrityError):
        store.create("third", "sha256:c", 8)  # only one building index at a time


def test_add_and_find_nearest(store: IndexStore) -> None:
    index = store.create("m", "d", DIM)
    texts = ["payment terminal error 502", "vacation policy", "terminal network cable"]
    assert store.add_embeddings(index, [(t, vec(t)) for t in texts]) == 3
    nearest = store.nearest(index, vec("payment terminal error"), k=3)
    assert len(nearest) == 3
    assert nearest[0][1] < nearest[1][1] <= nearest[2][1]
    assert store.embedding_count(index.id) == 3


def test_duplicates_are_not_stored_twice(store: IndexStore) -> None:
    index = store.create("m", "d", DIM)
    assert store.add_embeddings(index, [("a", vec("a")), ("b", vec("b"))]) == 2
    assert store.add_embeddings(index, [("a", vec("a")), ("c", vec("c"))]) == 1
    assert store.embedding_count(index.id) == 3
    assert len(store.nearest(index, vec("a"), k=10)) == 3


def test_wrong_dimension_is_rejected_and_nothing_stored(store: IndexStore) -> None:
    index = store.create("m", "d", DIM)
    with pytest.raises(IncompatibleVectorError, match="expects 16"):
        store.add_embeddings(index, [("a", vec("a")), ("b", [1.0, 2.0])])
    assert store.embedding_count(index.id) == 0
    with pytest.raises(IncompatibleVectorError):
        store.nearest(index, [1.0] * (DIM + 1), k=1)
    with pytest.raises(IncompatibleVectorError, match="no direction"):
        store.add_embeddings(index, [("z", [0.0] * DIM)])


def test_indexes_are_isolated(store: IndexStore) -> None:
    a = store.create("model-a", "d1", DIM)
    b = store.create("model-b", "d2", 8)
    store.add_embeddings(a, [("x", vec("x"))])
    assert store.nearest(b, fake_vector("x", 8), k=5) == []
    with pytest.raises(IncompatibleVectorError):
        store.add_embeddings(b, [("x", vec("x"))])  # 16 dimensions into an 8-dimension index


def test_embeddings_survive_reopen(store: IndexStore, db: Database) -> None:
    index = store.create("m", "d", DIM)
    store.add_embeddings(index, [("a", vec("alpha")), ("b", vec("beta"))])
    reopened = Database(db.path)
    assert reopened.initialize() == []
    again = IndexStore(reopened)
    assert again.active() == index
    assert again.nearest(index, vec("alpha"), k=1)[0][1] == pytest.approx(0, abs=1e-6)


def test_pending_chunks_progress_and_next_document(
    store: IndexStore, repo: DocumentRepository
) -> None:
    index = store.create("m", "d", DIM)
    first = add_document(repo, ["one", "two", "one"])  # repeated text needs one embedding
    second = add_document(repo, ["three"])
    pending = store.pending_chunks(index.id, first.id, limit=10)
    assert [p.content for p in pending] == ["one", "two"]
    assert store.next_document(index.id) == first.id

    checksums = {c.content: c.content_checksum for c in repo.chunks(first.id)[0]}
    store.add_embeddings(index, [(checksums["one"], vec("one"))])
    progress = store.progress(index.id)
    assert (progress[first.id].indexed_chunks, progress[first.id].total_chunks) == (2, 3)
    store.add_embeddings(index, [(checksums["two"], vec("two"))])
    assert store.pending_chunks(index.id, first.id, limit=10) == []
    assert store.next_document(index.id) == second.id
    assert store.progress(index.id)[first.id].indexed_chunks == 3


def test_failures_skip_a_document_until_cleared(
    store: IndexStore, repo: DocumentRepository
) -> None:
    index = store.create("m", "d", DIM)
    document = add_document(repo, ["text"])
    store.record_failure(document.id, index.id, "embedding_failed", "boom")
    store.record_failure(document.id, index.id, "embedding_failed", "boom again")
    failure = store.failures(index.id)[document.id]
    assert (failure.attempts, failure.error_message) == (2, "boom again")
    assert store.next_document(index.id) is None
    assert store.clear_failures(document.id) == 1
    assert store.next_document(index.id) == document.id
    store.record_failure("f" * 32, index.id, "x", "y")  # a deleted document is ignored
    assert store.failures(index.id).keys() == set()


def test_deleted_and_reprocessed_chunks_leave_prunable_orphans(
    store: IndexStore, repo: DocumentRepository
) -> None:
    index = store.create("m", "d", DIM)
    kept = add_document(repo, ["shared text", "kept only"])
    gone = add_document(repo, ["shared text", "gone only"])
    for document in (kept, gone):
        chunks = repo.chunks(document.id)[0]
        store.add_embeddings(index, [(c.content_checksum, vec(c.content)) for c in chunks])
    assert store.embedding_count(index.id) == 3
    repo.delete(gone.id)
    assert store.prune(index.id) == 1  # "gone only"; "shared text" is still used
    assert store.embedding_count(index.id) == 2
    assert len(store.nearest(index, vec("gone only"), k=10)) == 2


def test_activate_replaces_the_old_index(store: IndexStore, db: Database) -> None:
    old = store.create("old", "d1", DIM)
    store.add_embeddings(old, [("a", vec("a"))])
    new = store.create("new", "d2", 8)
    store.activate(new.id)
    active = store.active()
    assert active is not None and (active.id, active.model_name) == (new.id, "new")
    assert store.get(old.id) is None
    assert vector_table(old.id) not in tables(db)
    assert store.embedding_count(old.id) == 0
    assert store.add_embeddings(old, [("b", vec("b"))]) == 0  # a removed index takes nothing


def test_discard_and_rebuild_vector_table(store: IndexStore, db: Database) -> None:
    index = store.create("m", "d", DIM)
    store.add_embeddings(index, [("a", vec("alpha")), ("b", vec("beta"))])
    with db.transaction(vector=True) as conn:
        conn.execute(f"DROP TABLE {vector_table(index.id)}")
    assert store.rebuild_vector_table(index) == 2
    assert store.nearest(index, vec("beta"), k=1)[0][1] == pytest.approx(0, abs=1e-6)
    store.discard(index.id)
    assert store.active() is None
    assert vector_table(index.id) not in tables(db)


def search_rows(db: Database, query: str) -> list[tuple[str, str]]:
    with db.transaction() as conn:
        return [
            (r[0], r[1])
            for r in conn.execute(
                "SELECT content, section FROM chunk_search WHERE chunk_search MATCH ?", (query,)
            )
        ]


def test_keyword_index_follows_chunks(db: Database, repo: DocumentRepository) -> None:
    document = add_document(
        repo, ["Ошибка ERR_CONNECTION_TIMEOUT"], sections=[("Руководство", "Сеть")]
    )
    assert search_rows(db, "ERR_CONNECTION_TIMEOUT") == [
        ("Ошибка ERR_CONNECTION_TIMEOUT", "Руководство / Сеть")
    ]
    assert search_rows(db, "сеть") == [("Ошибка ERR_CONNECTION_TIMEOUT", "Руководство / Сеть")]
    repo.reset(document.id, ["processed"])  # reprocess removes chunks
    assert search_rows(db, "ERR_CONNECTION_TIMEOUT") == []
    add_document(repo, ["again ERR_CONNECTION_TIMEOUT"])
    other = add_document(repo, ["other"])
    repo.delete(other.id)
    assert search_rows(db, "other") == []
    assert len(search_rows(db, "ERR_CONNECTION_TIMEOUT")) == 1


def test_migration_backfills_keyword_index_for_existing_chunks(tmp_path: Path) -> None:
    db = Database(tmp_path / "old.db")
    db.initialize(MIGRATIONS[:2])  # a Phase 3 database
    # Written with SQL: the current repository expects columns added by later migrations.
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO documents (id, original_filename, storage_path, mime_type, file_size, "
            "checksum, status, created_at, updated_at) VALUES "
            "('d1', 'a.md', 'd1/original.md', 'text/markdown', 1, 'c1', 'processed', '', '')"
        )
        conn.execute(
            "INSERT INTO document_chunks (document_id, chunk_index, content, token_count, "
            "section_title, section_path, content_checksum, created_at) VALUES "
            "('d1', 0, 'Существующий документ DEVICE-X200', 9, 'Раздел', '[\"Раздел\"]', "
            "'x', '')"
        )
    assert db.initialize() == [3, 4, 5]
    assert search_rows(db, '"DEVICE-X200"') == [("Существующий документ DEVICE-X200", "Раздел")]
