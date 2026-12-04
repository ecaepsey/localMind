"""Knowledge base facade: model status and download, indexing status, reindexing, search."""

import asyncio
from dataclasses import dataclass
from typing import Literal

from localmind.core.errors import AppError
from localmind.db import Database
from localmind.modules.knowledge.download import DownloadState, ModelDownloader
from localmind.modules.knowledge.indexer import KnowledgeIndexer, ModelState
from localmind.modules.knowledge.models import DocumentProgress, EmbeddingIndex, IndexingFailure
from localmind.modules.knowledge.retrieval import RetrievalResult, RetrievalService, SearchMode
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.base import ProviderError

# Download sizes shown before installing, so nothing large is fetched unannounced.
KNOWN_MODEL_SIZES = {"bge-m3": 1_157_700_000}

IndexingStatus = Literal[
    "not_indexed", "waiting_for_model", "queued", "indexing", "indexed", "failed", "stale"
]


@dataclass(frozen=True, slots=True)
class DocumentIndexing:
    document_id: str
    status: IndexingStatus
    indexed_chunks: int
    total_chunks: int
    error_code: str | None = None
    error_message: str | None = None

    @property
    def progress(self) -> float:
        return 100.0 if not self.total_chunks else self.indexed_chunks / self.total_chunks * 100


@dataclass(frozen=True, slots=True)
class ModelStatus:
    name: str
    state: ModelState | Literal["downloading"]
    detail: str | None
    installed: bool
    size_bytes: int | None
    download_size_bytes: int | None
    download: DownloadState


@dataclass(frozen=True, slots=True)
class KnowledgeStatus:
    model: ModelStatus
    active_index: EmbeddingIndex | None
    active_embeddings: int
    rebuilding: EmbeddingIndex | None
    rebuild_indexed_chunks: int
    rebuild_total_chunks: int
    documents: dict[IndexingStatus, int]
    vector_search_available: bool


class KnowledgeService:
    def __init__(
        self,
        db: Database,
        store: IndexStore,
        indexer: KnowledgeIndexer,
        retrieval: RetrievalService,
        downloader: ModelDownloader,
    ) -> None:
        self.db = db
        self.store = store
        self.indexer = indexer
        self.retrieval = retrieval
        self.downloader = downloader

    async def start(self) -> None:
        await self.indexer.start()

    async def stop(self) -> None:
        await self.downloader.stop()
        await self.indexer.stop()

    def changed(self) -> None:
        """Documents were processed, reprocessed or deleted."""
        self.indexer.notify()

    async def search(
        self,
        query: str,
        top_k: int,
        mode: SearchMode,
        document_ids: list[str] | None,
        collection_ids: list[str] | None = None,
    ) -> RetrievalResult:
        return await self.retrieval.search(
            query, top_k, mode, document_ids, collection_ids=collection_ids
        )

    async def model_status(self) -> ModelStatus:
        """The configured model as the runtime sees it now."""
        name = self.indexer.model
        installed, size = False, None
        state: ModelState | Literal["downloading"]
        try:
            info = await self.indexer.provider.get_model_info(name)
            installed, size = info.installed, info.size_bytes
            state = "ready" if installed else "missing"
        except ProviderError:
            state = "unavailable"
        if self.downloader.running:
            state = "downloading"
        elif installed and self.indexer.state.model_state == "unsupported":
            state = "unsupported"
        return ModelStatus(
            name=name,
            state=state,
            detail=self.indexer.state.detail if state == "unsupported" else None,
            installed=installed,
            size_bytes=size,
            download_size_bytes=KNOWN_MODEL_SIZES.get(name.removesuffix(":latest")),
            download=self.downloader.state,
        )

    def download_model(self) -> DownloadState:
        if not self.downloader.start(self.indexer.model):
            raise AppError(
                "download_in_progress", "The model is already being downloaded.", status_code=409
            )
        return self.downloader.state

    async def status(self) -> KnowledgeStatus:
        model = await self.model_status()

        def load() -> tuple[
            EmbeddingIndex | None, EmbeddingIndex | None, int, dict[str, DocumentIndexing]
        ]:
            active, building = self.store.active(), self.store.building()
            count = self.store.embedding_count(active.id) if active else 0
            return active, building, count, self._indexing(active, building)

        active, building, count, documents = await asyncio.to_thread(load)
        counts: dict[IndexingStatus, int] = {}
        for item in documents.values():
            counts[item.status] = counts.get(item.status, 0) + 1
        rebuild_done = rebuild_total = 0
        if building is not None:
            progress = await asyncio.to_thread(self.store.progress, building.id)
            rebuild_done = sum(p.indexed_chunks for p in progress.values())
            rebuild_total = sum(p.total_chunks for p in progress.values())
        return KnowledgeStatus(
            model=model,
            active_index=active,
            active_embeddings=count,
            rebuilding=building,
            rebuild_indexed_chunks=rebuild_done,
            rebuild_total_chunks=rebuild_total,
            documents=counts,
            vector_search_available=self.db.vector_search_available,
        )

    async def document_indexing(
        self, document_ids: list[str] | None = None
    ) -> dict[str, DocumentIndexing]:
        def load() -> dict[str, DocumentIndexing]:
            return self._indexing(self.store.active(), self.store.building())

        documents = await asyncio.to_thread(load)
        if document_ids is None:
            return documents
        return {i: documents[i] for i in document_ids if i in documents}

    async def reindex_document(self, document_id: str) -> None:
        """Retry a document whose indexing failed; anything missing is queued anyway."""
        await asyncio.to_thread(self.store.clear_failures, document_id)
        self.indexer.notify()

    async def reindex_all(self, *, rebuild: bool) -> None:
        """Retry all failures. With `rebuild`, embed everything again into a new index while
        the current one keeps serving searches."""
        await asyncio.to_thread(self.store.clear_failures)
        if rebuild:
            index = await self.indexer.target_index()
            if index is None:
                raise AppError(
                    "embedding_model_unavailable",
                    "The embedding model is not installed or not running.",
                    status_code=409,
                )

            def recreate() -> None:
                building = self.store.building()
                if building is not None:
                    self.store.discard(building.id)
                if self.store.active() is None:
                    return
                self.store.create(index.model_name, index.model_digest, index.dimension)

            await asyncio.to_thread(recreate)
        self.indexer.notify()

    def _indexing(
        self, active: EmbeddingIndex | None, building: EmbeddingIndex | None
    ) -> dict[str, DocumentIndexing]:
        """Indexing status of every processed document, derived from the data."""
        target = building or active
        if target is None:
            documents = self._processed_documents()
            status: IndexingStatus = "waiting_for_model"
            return {d: DocumentIndexing(d, status, 0, total) for d, total in documents.items()}
        progress = self.store.progress(target.id)
        failures = self.store.failures(target.id)
        old = self.store.progress(active.id) if building is not None and active else {}
        model_ready = self.indexer.state.model_state == "ready"
        return {
            document_id: _document_status(
                p,
                failures.get(document_id),
                old.get(document_id),
                current=self.indexer.state.current_document == document_id,
                model_ready=model_ready,
            )
            for document_id, p in progress.items()
        }

    def _processed_documents(self) -> dict[str, int]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT d.id, COUNT(c.id) FROM documents d "
                "JOIN document_chunks c ON c.document_id = d.id "
                "WHERE d.status = 'processed' GROUP BY d.id"
            ).fetchall()
        return {row[0]: int(row[1]) for row in rows}


def _document_status(
    progress: DocumentProgress,
    failure: IndexingFailure | None,
    previous: DocumentProgress | None,
    *,
    current: bool,
    model_ready: bool,
) -> DocumentIndexing:
    def make(status: IndexingStatus) -> DocumentIndexing:
        return DocumentIndexing(
            progress.document_id,
            status,
            progress.indexed_chunks,
            progress.total_chunks,
            failure.error_code if failure and status == "failed" else None,
            failure.error_message if failure and status == "failed" else None,
        )

    if progress.indexed_chunks == progress.total_chunks:
        return make("indexed")
    if failure is not None:
        return make("failed")
    if current:
        return make("indexing")
    if previous is not None and previous.indexed_chunks == previous.total_chunks:
        return make("stale")  # searchable in the previous index while a new one builds
    return make("queued" if model_ready else "waiting_for_model")
