"""Shared helpers for the evaluation and benchmark scripts (development tools, not shipped)."""

import asyncio
import hashlib
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

from localmind.db import Database
from localmind.modules.documents.chunking import Chunk, ChunkingConfig, chunk_document
from localmind.modules.documents.extraction import extract
from localmind.modules.documents.models import Document
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.indexer import KnowledgeIndexer
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.embeddings import EmbeddingProvider

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def open_database(data_dir: Path) -> Database:
    db = Database(data_dir / "localmind.db")
    db.initialize()
    return db


def add_chunks(repo: DocumentRepository, name: str, chunks: list[Chunk], n: int) -> str:
    """Store a processed document with the given chunks, bypassing upload and extraction."""
    document_id = hashlib.md5(f"{name}-{n}".encode(), usedforsecurity=False).hexdigest()
    created = T0 + timedelta(seconds=n)
    repo.create(
        Document(
            id=document_id,
            original_filename=name,
            storage_path=f"{document_id}/original",
            mime_type="text/markdown",
            file_size=0,
            checksum=hashlib.sha256(document_id.encode()).hexdigest(),
            status="uploaded",
            created_at=created,
            updated_at=created,
        )
    )
    with repo.db.transaction() as conn:
        conn.execute("UPDATE documents SET status = 'processing' WHERE id = ?", (document_id,))
    repo.complete(
        document_id, 0, chunks=chunks, page_count=None, text_preview="", chunking_config="{}"
    )
    return document_id


def ingest_markdown(
    repo: DocumentRepository, folder: Path, config: ChunkingConfig, *, offset: int = 0
) -> int:
    """Extract and chunk every Markdown file in `folder` with the real pipeline."""
    total = 0
    for n, path in enumerate(sorted(folder.glob("*.md"))):
        chunks = chunk_document(extract(path.read_bytes(), "markdown"), config)
        add_chunks(repo, path.name, chunks, offset + n)
        total += len(chunks)
    return total


async def index_all(
    db: Database, provider: EmbeddingProvider, model: str, batch_size: int = 8
) -> KnowledgeIndexer:
    indexer = KnowledgeIndexer(IndexStore(db), provider, model, batch_size=batch_size)
    await indexer.start()
    try:
        await asyncio.wait_for(indexer.wait_idle(), 3600)
    finally:
        await indexer.stop()
    if indexer.state.model_state != "ready":
        raise SystemExit(f"Embedding model not ready: {indexer.state.model_state}")
    return indexer


_COMPONENTS = ["card reader", "printer", "modem", "battery", "display", "keypad", "Wi-Fi module"]
_ACTIONS = [
    "restart the device",
    "clean the contacts",
    "replace the cable",
    "update the firmware",
    "contact service",
]
_RU_COMPONENTS = ["считыватель карт", "принтер", "модем", "аккумулятор", "экран"]


def distractor_documents(count: int, per_document: int = 25) -> list[tuple[str, list[Chunk]]]:
    """Deterministic look-alike technical text: error codes and models close to, but never
    equal to, the identifiers in the evaluation queries."""
    rng = random.Random(42)  # noqa: S311 - reproducible test data, not security
    documents = []
    for d in range(0, count, per_document):
        chunks = []
        for i in range(d, min(d + per_document, count)):
            code = 1000 + i
            component = rng.choice(_COMPONENTS)
            if i % 3 == 0:
                text = (
                    f"Error E-{code} on terminal DEVICE-X{2000 + i}: the {component} reports a "
                    f"fault. To fix it, {rng.choice(_ACTIONS)} and try the payment again."
                )
            elif i % 3 == 1:
                text = (
                    f"Scanner code SCN-{100 + i} means the {component} needs attention. "
                    f"Operators should {rng.choice(_ACTIONS)} before the next shift."
                )
            else:
                text = (
                    f"Ошибка E-{code}: неисправность, компонент «{rng.choice(_RU_COMPONENTS)}». "
                    "Перезагрузите устройство и повторите операцию."
                )
            text += f" Reference {i}."
            chunks.append(Chunk(len(chunks), text, len(text) // 4, None, None, ("Error catalog",)))
        documents.append((f"catalog-{d // per_document:03d}.md", chunks))
    return documents
