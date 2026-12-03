"""Helpers that put processed documents with chunks into a database for knowledge tests."""

import hashlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from localmind.modules.documents.chunking import Chunk
from localmind.modules.documents.models import Document
from localmind.modules.documents.repository import DocumentRepository

T0 = datetime(2026, 12, 1, tzinfo=UTC)
_counter = 0


def add_document(
    repo: DocumentRepository,
    texts: Sequence[str],
    *,
    name: str = "",
    sections: Sequence[tuple[str, ...]] | None = None,
    pages: Sequence[int | None] | None = None,
) -> Document:
    """A processed document whose chunks are `texts`."""
    global _counter
    _counter += 1
    created = T0 + timedelta(seconds=_counter)
    document_id = hashlib.md5(f"doc-{_counter}".encode(), usedforsecurity=False).hexdigest()
    repo.create(
        Document(
            id=document_id,
            original_filename=name or f"doc-{_counter}.md",
            storage_path=f"{document_id}/original.md",
            mime_type="text/markdown",
            file_size=100,
            checksum=hashlib.sha256(document_id.encode()).hexdigest(),
            status="uploaded",
            created_at=created,
            updated_at=created,
        )
    )
    # Claim this document directly: other tests may leave older documents queued.
    with repo.db.transaction() as conn:
        conn.execute("UPDATE documents SET status = 'processing' WHERE id = ?", (document_id,))
    chunks = [
        Chunk(
            i,
            text,
            len(text) // 4,
            pages[i] if pages else None,
            pages[i] if pages else None,
            sections[i] if sections else (),
        )
        for i, text in enumerate(texts)
    ]
    assert repo.complete(
        document_id,
        0,
        chunks=chunks,
        page_count=None,
        text_preview="",
        chunking_config="{}",
    )
    document = repo.get(document_id)
    assert document is not None
    return document
