from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from localmind.db import Database
from localmind.modules.documents.chunking import Chunk
from localmind.modules.documents.models import Document, DocumentStats
from localmind.modules.documents.repository import DocumentRepository, DuplicateDocumentError

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "localmind.db")
    database.initialize()
    return database


@pytest.fixture
def repo(db: Database) -> DocumentRepository:
    return DocumentRepository(db)


def make(n: int, name: str = "", **changes: object) -> Document:
    created = T0 + timedelta(minutes=n)
    document = Document(
        id=f"{n:032x}",
        original_filename=name or f"doc-{n}.pdf",
        storage_path=f"{n:032x}/original.pdf",
        mime_type="application/pdf",
        file_size=1000 + n,
        checksum=f"{n:064x}",
        status="uploaded",
        created_at=created,
        updated_at=created,
    )
    return Document(**{**_fields(document), **changes})  # type: ignore[arg-type]


def _fields(document: Document) -> dict[str, object]:
    return {name: getattr(document, name) for name in Document.__slots__}


def chunks(count: int) -> list[Chunk]:
    return [
        Chunk(i, f"Chunk {i} text", 4, i + 1, i + 2, ("Guide", f"Part {i}")) for i in range(count)
    ]


def process(repo: DocumentRepository, count: int = 3) -> Document:
    claimed = repo.claim_next()
    assert claimed is not None
    assert repo.complete(
        claimed.id,
        claimed.generation,
        chunks=chunks(count),
        page_count=5,
        text_preview="Chunk 0",
        chunking_config="{}",
    )
    document = repo.get(claimed.id)
    assert document is not None
    return document


def test_create_get_and_survive_reopen(repo: DocumentRepository, db: Database) -> None:
    document = make(1, "Руководство.pdf")
    repo.create(document)
    assert repo.get(document.id) == document
    assert DocumentRepository(Database(db.path)).get(document.id) == document
    assert repo.get("missing") is None


def test_duplicate_checksum_is_rejected_with_existing_document(repo: DocumentRepository) -> None:
    first = repo.create(make(1))
    with pytest.raises(DuplicateDocumentError) as exc_info:
        repo.create(make(2, checksum=first.checksum))
    assert exc_info.value.existing == first
    assert repo.stats().total == 1


def test_list_newest_first_with_pagination(repo: DocumentRepository) -> None:
    for n in range(5):
        repo.create(make(n))
    items, total = repo.list_documents(offset=1, limit=2)
    assert total == 5
    assert [d.id for d in items] == [make(3).id, make(2).id]


def test_search_by_filename_ignores_case_including_cyrillic(repo: DocumentRepository) -> None:
    repo.create(make(1, "Руководство по API.pdf"))
    repo.create(make(2, "deployment_GUIDE.md"))
    repo.create(make(3, "100%_ready.txt"))
    assert [d.original_filename for d in repo.list_documents(query="РУКОВОДСТВО")[0]] == [
        "Руководство по API.pdf"
    ]
    assert repo.list_documents(query="guide")[1] == 1
    assert repo.list_documents(query="%")[1] == 1  # no LIKE wildcards
    assert repo.list_documents(query="_")[1] == 2


def test_status_filter_and_stats(repo: DocumentRepository) -> None:
    for n in range(4):
        repo.create(make(n))
    process(repo)
    claimed = repo.claim_next()
    assert claimed is not None
    repo.fail(claimed.id, claimed.generation, "pdf_corrupted", "Broken")
    repo.claim_next()
    stats = repo.stats()
    assert stats == DocumentStats(
        total=4, uploaded=1, processing=1, processed=1, failed=1, total_bytes=stats.total_bytes
    )
    assert stats.total_bytes == sum(d.file_size for d in repo.list_documents()[0])
    assert [d.status for d in repo.list_documents(status="failed")[0]] == ["failed"]


def test_claim_takes_oldest_and_never_the_same_document_twice(repo: DocumentRepository) -> None:
    repo.create(make(2))
    repo.create(make(1))
    first, second = repo.claim_next(), repo.claim_next()
    assert first is not None and second is not None
    assert (first.id, first.status) == (make(1).id, "processing")
    assert second.id == make(2).id
    assert repo.claim_next() is None


def test_complete_persists_chunks_with_metadata(repo: DocumentRepository, db: Database) -> None:
    repo.create(make(1))
    document = process(repo, count=3)
    assert document.status == "processed"
    assert (document.chunk_count, document.page_count) == (3, 5)
    assert document.processed_at is not None
    assert document.chunking_config == "{}"
    stored, total = DocumentRepository(Database(db.path)).chunks(document.id)
    assert total == 3
    assert [c.chunk_index for c in stored] == [0, 1, 2]
    first = stored[0]
    assert (first.content, first.page_start, first.page_end) == ("Chunk 0 text", 1, 2)
    assert (first.section_title, first.section_path) == ("Part 0", ("Guide", "Part 0"))
    assert first.content_checksum == chunks(1)[0].content_checksum
    page, total = repo.chunks(document.id, offset=1, limit=1)
    assert ([c.chunk_index for c in page], total) == ([1], 3)


def test_fail_records_error(repo: DocumentRepository) -> None:
    repo.create(make(1))
    claimed = repo.claim_next()
    assert claimed is not None
    assert repo.fail(claimed.id, claimed.generation, "ocr_required", "Scanned")
    document = repo.get(claimed.id)
    assert document is not None
    assert (document.status, document.error_code, document.error_message) == (
        "failed",
        "ocr_required",
        "Scanned",
    )


def test_retry_only_from_allowed_status(repo: DocumentRepository) -> None:
    repo.create(make(1))
    document, reset = repo.reset(make(1).id, ["failed"])
    assert reset is False
    assert document is not None and document.status == "uploaded"
    assert repo.reset("f" * 32, ["failed"]) == (None, False)


def test_reprocess_replaces_chunks_without_duplicates(repo: DocumentRepository) -> None:
    repo.create(make(1))
    first = process(repo, count=3)
    document, reset = repo.reset(first.id, ["processed", "failed"])
    assert reset and document is not None
    assert (document.status, document.chunk_count, document.generation) == ("uploaded", 0, 1)
    assert repo.chunks(first.id)[1] == 0
    again = process(repo, count=2)
    assert again.chunk_count == 2
    assert [c.chunk_index for c in repo.chunks(first.id)[0]] == [0, 1]


def test_stale_job_cannot_save_after_reset_or_delete(repo: DocumentRepository) -> None:
    repo.create(make(1))
    repo.create(make(2))
    old = repo.claim_next()
    assert old is not None
    repo.reset(old.id, ["processing"])
    assert not repo.complete(
        old.id, old.generation, chunks=chunks(2), page_count=1, text_preview="", chunking_config=""
    )
    assert not repo.fail(old.id, old.generation, "x", "y")
    assert repo.chunks(old.id)[1] == 0
    current = repo.get(old.id)
    assert current is not None and current.status == "uploaded"

    deleted = repo.claim_next()
    assert deleted is not None and deleted.id == old.id
    repo.delete(deleted.id)
    assert not repo.complete(
        deleted.id,
        deleted.generation,
        chunks=chunks(2),
        page_count=1,
        text_preview="",
        chunking_config="",
    )
    assert repo.get(deleted.id) is None


def test_interrupted_jobs_are_requeued(repo: DocumentRepository) -> None:
    repo.create(make(1))
    claimed = repo.claim_next()
    assert claimed is not None
    assert repo.requeue_interrupted() == 1
    document = repo.get(claimed.id)
    assert document is not None
    assert (document.status, document.generation) == ("uploaded", claimed.generation + 1)


def test_delete_removes_chunks(repo: DocumentRepository, db: Database) -> None:
    repo.create(make(1))
    document = process(repo)
    assert repo.delete(document.id) == document
    assert repo.delete(document.id) is None
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
