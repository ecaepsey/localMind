"""API schemas for embeddings, indexing and search. Mirrored in frontend/src/api/types.ts."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from localmind.modules.knowledge.download import DownloadState, DownloadStatus
from localmind.modules.knowledge.retrieval import (
    RetrievalResult,
    RetrievedChunk,
    SearchMode,
    SearchWarning,
)
from localmind.modules.knowledge.service import (
    DocumentIndexing,
    IndexingStatus,
    KnowledgeStatus,
    ModelStatus,
)

ModelStateOut = Literal["checking", "ready", "missing", "unavailable", "unsupported", "downloading"]


class DownloadSchema(BaseModel):
    status: DownloadStatus
    completed_bytes: int
    total_bytes: int | None
    progress: float | None  # 0-100
    error_code: str | None
    error_message: str | None

    @classmethod
    def from_domain(cls, d: DownloadState) -> Self:
        return cls(
            status=d.status,
            completed_bytes=d.completed_bytes,
            total_bytes=d.total_bytes,
            progress=None if d.fraction is None else round(d.fraction * 100, 1),
            error_code=d.error_code,
            error_message=d.error_message,
        )


class EmbeddingModelSchema(BaseModel):
    name: str
    state: ModelStateOut
    detail: str | None
    installed: bool
    size_bytes: int | None
    # Approximate download size, when known, shown before installing.
    download_size_bytes: int | None
    download: DownloadSchema

    @classmethod
    def from_domain(cls, m: ModelStatus) -> Self:
        d = m.download
        return cls(
            name=m.name,
            state=m.state,
            detail=m.detail,
            installed=m.installed,
            size_bytes=m.size_bytes,
            download_size_bytes=m.download_size_bytes,
            download=DownloadSchema.from_domain(d),
        )


class IndexSchema(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: str
    dimension: int
    embeddings: int


class RebuildSchema(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_name: str
    indexed_chunks: int
    total_chunks: int


class KnowledgeStatusSchema(BaseModel):
    model: EmbeddingModelSchema
    index: IndexSchema | None
    # A new index being built (model change or rebuild); the current one serves searches.
    rebuild: RebuildSchema | None
    # Processed documents by indexing status.
    documents: dict[IndexingStatus, int]
    vector_search_available: bool

    @classmethod
    def from_domain(cls, s: KnowledgeStatus) -> Self:
        return cls(
            model=EmbeddingModelSchema.from_domain(s.model),
            index=IndexSchema(
                model_name=s.active_index.model_name,
                dimension=s.active_index.dimension,
                embeddings=s.active_embeddings,
            )
            if s.active_index
            else None,
            rebuild=RebuildSchema(
                model_name=s.rebuilding.model_name,
                indexed_chunks=s.rebuild_indexed_chunks,
                total_chunks=s.rebuild_total_chunks,
            )
            if s.rebuilding
            else None,
            documents=s.documents,
            vector_search_available=s.vector_search_available,
        )


class DocumentIndexingSchema(BaseModel):
    document_id: str
    indexing_status: IndexingStatus
    indexed_chunks: int
    total_chunks: int
    progress: float
    error_code: str | None
    error_message: str | None

    @classmethod
    def from_domain(cls, d: DocumentIndexing) -> Self:
        return cls(
            document_id=d.document_id,
            indexing_status=d.status,
            indexed_chunks=d.indexed_chunks,
            total_chunks=d.total_chunks,
            progress=round(d.progress, 1),
            error_code=d.error_code,
            error_message=d.error_message,
        )


class DocumentIndexingListSchema(BaseModel):
    documents: list[DocumentIndexingSchema]


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    mode: SearchMode = "hybrid"
    top_k: Annotated[int, Field(ge=1)] = 5
    document_ids: Annotated[list[str], Field(max_length=500)] | None = None
    # Only documents in these collections (as an assistant limited to them would search).
    collection_ids: Annotated[list[str], Field(max_length=200)] | None = None


class RetrievedChunkSchema(BaseModel):
    chunk_id: int
    document_id: str
    document_name: str
    chunk_index: int
    content: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    section_path: list[str]
    semantic_score: float | None
    semantic_rank: int | None
    keyword_rank: int | None
    hybrid_score: float | None
    index_id: int | None

    @classmethod
    def from_domain(cls, c: RetrievedChunk) -> Self:
        return cls(
            chunk_id=c.chunk_id,
            document_id=c.document_id,
            document_name=c.document_name,
            chunk_index=c.chunk_index,
            content=c.content,
            page_start=c.page_start,
            page_end=c.page_end,
            section_title=c.section_title,
            section_path=list(c.section_path),
            semantic_score=None if c.semantic_score is None else round(c.semantic_score, 4),
            semantic_rank=c.semantic_rank,
            keyword_rank=c.keyword_rank,
            hybrid_score=None if c.hybrid_score is None else round(c.hybrid_score, 6),
            index_id=c.index_id,
        )


class SearchResponse(BaseModel):
    query: str
    requested_mode: SearchMode
    effective_mode: SearchMode
    results: list[RetrievedChunkSchema]
    total_results: int
    duration_ms: float
    warnings: list[SearchWarning]
    timings_ms: dict[str, float]

    @classmethod
    def from_domain(cls, r: RetrievalResult) -> Self:
        return cls(
            query=r.query,
            requested_mode=r.requested_mode,
            effective_mode=r.effective_mode,
            results=[RetrievedChunkSchema.from_domain(c) for c in r.results],
            total_results=r.total_results,
            duration_ms=r.duration_ms,
            warnings=r.warnings,
            timings_ms=r.timings_ms,
        )


class ReindexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Embed everything again into a new index (the current one serves searches meanwhile).
    rebuild: bool = False
