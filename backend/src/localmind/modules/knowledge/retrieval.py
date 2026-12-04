"""Retrieval: semantic, keyword and hybrid search over document chunks.

Independent of chat and of the generation model, so Phase 5 can call `RetrievalService.search`
before building a prompt. Only chunks of processed documents are ever returned; vectors are
matched to chunks through their content checksum, so deleted or reprocessed text cannot come
back. Retrieved text is untrusted document content: callers must treat it as data.
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from localmind.core.errors import AppError
from localmind.db import Database, DatabaseError
from localmind.modules.knowledge.keyword import KeywordScope, document_scope, keyword_candidates
from localmind.modules.knowledge.models import EmbeddingIndex
from localmind.modules.knowledge.store import IndexStore, encode_vector
from localmind.providers.base import ProviderError
from localmind.providers.embeddings import EmbeddingProvider

logger = logging.getLogger(__name__)

SearchMode = Literal["hybrid", "semantic", "keyword"]
# Stable codes for degraded results; shown to users translated.
SearchWarning = Literal[
    "semantic_unavailable",  # hybrid fell back to keyword search
    "index_incomplete",  # some documents are not fully indexed yet
]


@dataclass(frozen=True, slots=True)
class RetrievalConfig:
    semantic_candidates: int = 20
    keyword_candidates: int = 20
    rrf_k: int = 60
    # Weight of each list in hybrid fusion: score = sum(weight / (rrf_k + rank)).
    semantic_weight: float = 1.0
    keyword_weight: float = 1.0
    # Which keyword matches count in hybrid mode. "all" (every query word present) scored
    # best in the evaluation: matching any word let common words outrank the semantic best
    # match. Keyword-only mode and the keyword fallback always use "any".
    hybrid_keyword_scope: KeywordScope = "all"
    # Semantic candidates below this cosine similarity are dropped; None keeps all.
    min_similarity: float | None = None
    max_query_chars: int = 1000
    max_top_k: int = 50


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    chunk_id: int
    document_id: str
    document_name: str
    chunk_index: int
    content: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    section_path: tuple[str, ...]
    # Cosine similarity (-1..1) to the query; a ranking signal, not a probability.
    semantic_score: float | None = None
    semantic_rank: int | None = None
    keyword_rank: int | None = None
    hybrid_score: float | None = None
    index_id: int | None = None
    content_checksum: str = ""


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    query: str
    requested_mode: SearchMode
    effective_mode: SearchMode
    results: list[RetrievedChunk]
    # Distinct candidates found before cutting to `top_k`.
    total_results: int
    duration_ms: float
    warnings: list[SearchWarning] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Candidate:
    chunk_id: int
    similarity: float | None = None
    semantic_rank: int | None = None
    keyword_rank: int | None = None
    hybrid_score: float | None = None


class SemanticUnavailableError(Exception):
    pass


class RetrievalService:
    def __init__(
        self,
        db: Database,
        store: IndexStore,
        provider: EmbeddingProvider,
        config: RetrievalConfig | None = None,
        *,
        index_complete: Callable[[], bool] | None = None,
    ) -> None:
        self.db = db
        self.store = store
        self.provider = provider
        self.config = config or RetrievalConfig()
        # Cheap answer to "is anything left to index?" (the indexer knows); without it the
        # database is asked, which takes tens of milliseconds at 50,000 chunks.
        self._index_complete = index_complete

    async def search(
        self,
        query: str,
        top_k: int = 5,
        mode: SearchMode = "hybrid",
        document_ids: Sequence[str] | None = None,
        *,
        keyword_query: str | None = None,
        collection_ids: Sequence[str] | None = None,
    ) -> RetrievalResult:
        """Raises `AppError` for invalid input, and `semantic_search_unavailable` (503) when
        `mode` is semantic and semantic search cannot run. Hybrid falls back to keyword search
        and says so in `effective_mode` and `warnings`. `keyword_query`, if given, is used for
        keyword matching instead of `query` (e.g. a follow-up enriched for semantic search).
        Only enabled documents are searched; `document_ids` and `collection_ids` narrow the
        search further (None: no restriction; empty: nothing)."""
        started = time.monotonic()
        text = query.strip()
        if not text:
            raise AppError("empty_query", "Enter something to search for.", status_code=422)
        if len(text) > self.config.max_query_chars:
            raise AppError(
                "query_too_long",
                f"The search text is longer than {self.config.max_query_chars} characters.",
                status_code=422,
            )
        if not 1 <= top_k <= self.config.max_top_k:
            raise AppError(
                "invalid_top_k",
                f"The number of results must be between 1 and {self.config.max_top_k}.",
                status_code=422,
            )

        timings: dict[str, float] = {}
        warnings: list[SearchWarning] = []
        semantic: list[_Candidate] = []
        keyword: list[_Candidate] = []
        effective: SearchMode = mode
        index: EmbeddingIndex | None = None

        if mode in ("semantic", "hybrid"):
            try:
                index, semantic = await self._semantic(text, document_ids, collection_ids, timings)
            except SemanticUnavailableError:
                if mode == "semantic":
                    raise AppError(
                        "semantic_search_unavailable",
                        "Search by meaning is not available: the embedding model is not "
                        "installed, not running, or nothing has been indexed yet.",
                        status_code=503,
                        retryable=True,
                    ) from None
                effective = "keyword"
                warnings.append("semantic_unavailable")
        if mode in ("keyword", "hybrid"):
            scope = self.config.hybrid_keyword_scope if effective == "hybrid" else "any"
            keyword_text = (keyword_query or text).strip() or text
            keyword = await self._keyword(
                keyword_text, document_ids, collection_ids, timings, scope
            )

        fusion_started = time.monotonic()
        ranked = _fuse(
            semantic,
            keyword,
            effective,
            self.config.rrf_k,
            (self.config.semantic_weight, self.config.keyword_weight),
        )
        timings["fusion_ms"] = _ms(fusion_started)
        chunks = await asyncio.to_thread(self._load, ranked[:top_k], index)
        if index is not None and effective != "keyword" and await self._incomplete(index):
            warnings.append("index_incomplete")

        duration = _ms(started)
        logger.info(
            "Search %s→%s: %d results of %d in %.0f ms",
            mode,
            effective,
            len(chunks),
            len(ranked),
            duration,
        )
        return RetrievalResult(
            query=text,
            requested_mode=mode,
            effective_mode=effective,
            results=chunks,
            total_results=len(ranked),
            duration_ms=duration,
            warnings=warnings,
            timings_ms=timings,
        )

    async def _semantic(
        self,
        text: str,
        document_ids: Sequence[str] | None,
        collection_ids: Sequence[str] | None,
        timings: dict[str, float],
    ) -> tuple[EmbeddingIndex, list[_Candidate]]:
        if not self.db.vector_search_available:
            raise SemanticUnavailableError
        index = await asyncio.to_thread(self.store.active)
        if index is None:
            raise SemanticUnavailableError
        embed_started = time.monotonic()
        try:
            # The query must be embedded by the same model as the indexed chunks.
            vector = await self.provider.embed(text, index.model_name)
        except ProviderError as exc:
            logger.warning("Query embedding failed: %s", type(exc).__name__)
            raise SemanticUnavailableError from None
        timings["embedding_ms"] = _ms(embed_started)
        search_started = time.monotonic()
        try:
            rows = await asyncio.to_thread(
                self._nearest_chunks, index, vector, document_ids, collection_ids
            )
        except (DatabaseError, ValueError) as exc:
            logger.warning("Vector search failed: %s", type(exc).__name__)
            raise SemanticUnavailableError from None
        timings["semantic_ms"] = _ms(search_started)
        candidates: list[_Candidate] = []
        for chunk_id, similarity in rows:
            if self.config.min_similarity is not None and similarity < self.config.min_similarity:
                continue
            candidates.append(_Candidate(chunk_id, similarity, len(candidates) + 1))
            if len(candidates) == self.config.semantic_candidates:
                break
        return index, candidates

    def _nearest_chunks(
        self,
        index: EmbeddingIndex,
        vector: Sequence[float],
        document_ids: Sequence[str] | None,
        collection_ids: Sequence[str] | None,
    ) -> list[tuple[int, float]]:
        """(chunk id, similarity) nearest first, among chunks in scope.

        Unrestricted searches ask the vector table for extra neighbours (some may belong to
        deleted chunks not yet pruned, or to disabled documents) and filter them. A search
        limited to documents or collections, or one where filtering left too few, compares
        the query with every embedding in scope instead, so a small collection is never
        crowded out by nearer chunks outside it.
        """
        filter_sql, params = document_scope(document_ids, collection_ids)
        if filter_sql == "AND 0":
            return []
        wanted = self.config.semantic_candidates
        if document_ids is None and collection_ids is None:
            k = min(wanted * 3, 4096)
            neighbours = self.store.nearest(index, vector, k=k)
            if not neighbours:
                return []
            distance = dict(neighbours)
            placeholders = ", ".join("?" * len(neighbours))
            with self.db.transaction() as conn:
                rows = conn.execute(
                    "SELECT e.id, c.id FROM chunk_embeddings e "
                    "JOIN document_chunks c ON c.content_checksum = e.content_checksum "
                    "JOIN documents d ON d.id = c.document_id AND d.status = 'processed' "
                    f"WHERE e.id IN ({placeholders}) {filter_sql}",
                    [*distance, *params],
                ).fetchall()
            pairs = sorted(
                ((int(chunk_id), distance[int(embedding_id)]) for embedding_id, chunk_id in rows),
                key=lambda pair: (pair[1], pair[0]),
            )
            if len(pairs) >= wanted or len(neighbours) < k:
                return [(chunk_id, 1.0 - d) for chunk_id, d in pairs]
        return [
            (chunk_id, 1.0 - d)
            for chunk_id, d in self._exact_nearest(index, vector, filter_sql, params, wanted * 3)
        ]

    def _exact_nearest(
        self,
        index: EmbeddingIndex,
        vector: Sequence[float],
        filter_sql: str,
        params: list[str],
        limit: int,
    ) -> list[tuple[int, float]]:
        """(chunk id, cosine distance) by comparing with every in-scope embedding."""
        blob = encode_vector(vector, index.dimension)
        with self.db.transaction(vector=True) as conn:
            rows = conn.execute(
                "SELECT c.id, vec_distance_cosine(e.vector, ?) AS distance "
                "FROM document_chunks c "
                "JOIN documents d ON d.id = c.document_id AND d.status = 'processed' "
                "JOIN chunk_embeddings e "
                "  ON e.index_id = ? AND e.content_checksum = c.content_checksum "
                f"WHERE 1 {filter_sql} ORDER BY distance, c.id LIMIT ?",
                [blob, index.id, *params, limit],
            ).fetchall()
        return [(int(row[0]), float(row[1])) for row in rows]

    async def _keyword(
        self,
        text: str,
        document_ids: Sequence[str] | None,
        collection_ids: Sequence[str] | None,
        timings: dict[str, float],
        scope: KeywordScope,
    ) -> list[_Candidate]:
        started = time.monotonic()

        def run() -> list[tuple[int, float]]:
            with self.db.transaction() as conn:
                return keyword_candidates(
                    conn,
                    text,
                    self.config.keyword_candidates,
                    document_ids,
                    scope,
                    collection_ids,
                )

        rows = await asyncio.to_thread(run)
        timings["keyword_ms"] = _ms(started)
        return [
            _Candidate(chunk_id, keyword_rank=rank) for rank, (chunk_id, _) in enumerate(rows, 1)
        ]

    async def _incomplete(self, index: EmbeddingIndex) -> bool:
        if self._index_complete is not None:
            return not self._index_complete()
        return await asyncio.to_thread(self.store.has_unindexed, index.id)

    def _load(self, ranked: list[_Candidate], index: EmbeddingIndex | None) -> list[RetrievedChunk]:
        if not ranked:
            return []
        ids = [c.chunk_id for c in ranked]
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT c.id, c.document_id, d.original_filename, c.chunk_index, c.content, "
                "c.page_start, c.page_end, c.section_title, c.section_path, c.content_checksum "
                "FROM document_chunks c JOIN documents d ON d.id = c.document_id "
                f"WHERE c.id IN ({', '.join('?' * len(ids))})",
                ids,
            ).fetchall()
        by_id = {int(row[0]): row for row in rows}
        results = []
        for candidate in ranked:
            row = by_id.get(candidate.chunk_id)
            if row is None:  # deleted between ranking and loading
                continue
            results.append(
                RetrievedChunk(
                    chunk_id=candidate.chunk_id,
                    document_id=row[1],
                    document_name=row[2],
                    chunk_index=int(row[3]),
                    content=row[4],
                    page_start=row[5],
                    page_end=row[6],
                    section_title=row[7],
                    section_path=tuple(_json_list(row[8])),
                    content_checksum=row[9],
                    semantic_score=candidate.similarity,
                    semantic_rank=candidate.semantic_rank,
                    keyword_rank=candidate.keyword_rank,
                    hybrid_score=candidate.hybrid_score,
                    index_id=index.id if candidate.semantic_rank is not None and index else None,
                )
            )
        return results


def _fuse(
    semantic: list[_Candidate],
    keyword: list[_Candidate],
    mode: SearchMode,
    rrf_k: int,
    weights: tuple[float, float] = (1.0, 1.0),
) -> list[_Candidate]:
    """Candidates in final order, deduplicated by chunk.

    Hybrid uses weighted Reciprocal Rank Fusion: score = sum of weight / (rrf_k + rank) over
    the lists a chunk appears in. Ties are broken by the better single rank, then by chunk
    id, so the order is deterministic.
    """
    if mode == "semantic":
        return semantic
    if mode == "keyword":
        return keyword
    merged: dict[int, _Candidate] = {c.chunk_id: c for c in semantic}
    for candidate in keyword:
        found = merged.get(candidate.chunk_id)
        merged[candidate.chunk_id] = (
            replace(found, keyword_rank=candidate.keyword_rank) if found else candidate
        )
    scored = [
        replace(
            c,
            hybrid_score=sum(
                weight / (rrf_k + rank)
                for weight, rank in zip(weights, (c.semantic_rank, c.keyword_rank), strict=True)
                if rank
            ),
        )
        for c in merged.values()
    ]
    return sorted(
        scored,
        key=lambda c: (
            -(c.hybrid_score or 0),
            min(r for r in (c.semantic_rank, c.keyword_rank) if r),
            c.chunk_id,
        ),
    )


def _json_list(value: str) -> list[str]:
    data = json.loads(value)
    return [str(x) for x in data] if isinstance(data, list) else []


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)
