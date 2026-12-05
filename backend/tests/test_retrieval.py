import asyncio
from pathlib import Path

import pytest

from localmind.core.errors import AppError
from localmind.db import Database
from localmind.modules.collections.repository import CollectionRepository
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.indexer import KnowledgeIndexer
from localmind.modules.knowledge.keyword import build_query, is_identifier
from localmind.modules.knowledge.retrieval import (
    RetrievalConfig,
    RetrievalService,
    _Candidate,
    _fuse,
)
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.fake_embeddings import FakeEmbeddingProvider
from tests.knowledge_helpers import add_document

MODEL = "fake-embed"

DOCS = {
    "terminal-guide.pdf": [
        "Error 502 indicates a connection failure between the payment terminal and server.",
        "Restart the payment terminal with the power button.",
    ],
    "api.md": [
        "POST /api/v1/payments creates a payment. Returns HTTP 502 when the gateway is down.",
        "ERR_CONNECTION_TIMEOUT means the gateway did not answer in 30 seconds.",
    ],
    "devices.md": [
        "DEVICE-X200 is the countertop model. DatabaseConnectionException is logged on failure.",
        "Ошибка подключения к сети: проверьте кабель.",
    ],
    "hr.md": ["Vacation requests are approved by the team lead."],
}


class Env:
    def __init__(self, tmp_path: Path, *, vector: bool = True) -> None:
        self.db = Database(tmp_path / "localmind.db", load_vector_extension=vector)
        self.db.initialize()
        self.repo = DocumentRepository(self.db)
        self.store = IndexStore(self.db)
        self.provider = FakeEmbeddingProvider(installed=[MODEL], dimension=256)
        self.service = RetrievalService(self.db, self.store, self.provider)
        self.ids: dict[str, str] = {}

    def add(
        self, name: str, texts: list[str], sections: list[tuple[str, ...]] | None = None
    ) -> str:
        document = add_document(
            self.repo, texts, name=name, sections=sections, pages=list(range(1, len(texts) + 1))
        )
        self.ids[name] = document.id
        return document.id

    async def index(self) -> None:
        indexer = KnowledgeIndexer(self.store, self.provider, MODEL, batch_size=8)
        await indexer.start()
        try:
            await asyncio.wait_for(indexer.wait_idle(), 5)
        finally:
            await indexer.stop()


@pytest.fixture
async def env(tmp_path: Path) -> Env:
    environment = Env(tmp_path)
    for name, texts in DOCS.items():
        environment.add(name, texts)
    await environment.index()
    return environment


def top_contents(result: object) -> list[str]:
    return [r.content for r in result.results]  # type: ignore[attr-defined]


# Keyword search


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("ERR_CONNECTION_TIMEOUT", "ERR_CONNECTION_TIMEOUT means"),
        ("HTTP 502", "POST /api/v1/payments"),
        ("POST /api/v1/payments", "POST /api/v1/payments"),
        ("/api/v1/payments", "POST /api/v1/payments"),
        ("DEVICE-X200", "DEVICE-X200"),
        ("x200", "DEVICE-X200"),
        ("DatabaseConnectionException", "DEVICE-X200"),
        ("ошибки подключения", "Ошибка подключения"),
        ("кабеля", "Ошибка подключения"),
    ],
)
async def test_keyword_search_finds_identifiers_and_word_forms(
    env: Env, query: str, expected: str
) -> None:
    result = await env.service.search(query, mode="keyword")
    assert result.effective_mode == "keyword"
    assert result.results[0].content.startswith(expected)
    assert result.results[0].keyword_rank == 1
    assert result.results[0].semantic_rank is None


async def test_keyword_identifier_does_not_match_its_parts_elsewhere(env: Env) -> None:
    env.add("other.md", ["The connection timeout is 30 seconds. ERR codes are listed below."])
    result = await env.service.search("ERR_CONNECTION_TIMEOUT", mode="keyword")
    assert [r.document_name for r in result.results] == ["api.md"]


async def test_section_headings_are_searchable(env: Env) -> None:
    env.add("manual.md", ["Unplug the device."], sections=[("Maintenance", "Cleaning")])
    result = await env.service.search("cleaning", mode="keyword")
    assert result.results[0].section_path == ("Maintenance", "Cleaning")
    assert result.results[0].section_title == "Cleaning"


@pytest.mark.parametrize(
    "query", ['"unbalanced', "AND OR NOT", "content:secret", "x* NEAR(a b)", "a^b", "-- ; DROP"]
)
async def test_search_syntax_in_queries_is_harmless(env: Env, query: str) -> None:
    result = await env.service.search(query, mode="keyword")
    assert isinstance(result.results, list)


def test_build_query() -> None:
    assert build_query("Как исправить ошибку?") == '"исправи"* OR "ошиб"*'
    assert build_query("the and или") is None
    assert build_query('say "hi"') == '"say" OR "hi"'


# Semantic and hybrid search


async def test_semantic_search_ranks_by_similarity(env: Env) -> None:
    result = await env.service.search("payment terminal restart power button", mode="semantic")
    assert result.effective_mode == "semantic"
    best = result.results[0]
    assert best.content.startswith("Restart the payment terminal")
    assert best.semantic_rank == 1 and best.keyword_rank is None
    assert best.semantic_score is not None and 0 < best.semantic_score <= 1
    scores = [r.semantic_score or 0 for r in result.results]
    assert scores == sorted(scores, reverse=True)
    assert best.index_id == env.store.active().id  # type: ignore[union-attr]
    assert (best.document_name, best.page_start, best.page_end) == ("terminal-guide.pdf", 2, 2)


async def test_hybrid_combines_and_deduplicates(env: Env) -> None:
    result = await env.service.search("payment terminal error 502", top_k=10)
    assert result.requested_mode == result.effective_mode == "hybrid"
    ids = [r.chunk_id for r in result.results]
    assert len(ids) == len(set(ids))
    both = [r for r in result.results if r.semantic_rank and r.keyword_rank]
    assert both, "some chunks are found by both methods"
    for r in result.results:
        expected = sum(1 / (60 + rank) for rank in (r.semantic_rank, r.keyword_rank) if rank)
        assert r.hybrid_score == pytest.approx(expected)
    scores = [r.hybrid_score or 0 for r in result.results]
    assert scores == sorted(scores, reverse=True)
    assert result.results[0].content.startswith("Error 502")


async def test_results_are_deterministic(env: Env) -> None:
    first = await env.service.search("payment gateway", top_k=10)
    second = await env.service.search("payment gateway", top_k=10)
    assert [r.chunk_id for r in first.results] == [r.chunk_id for r in second.results]


def test_rank_fusion_ties_and_modes() -> None:
    semantic = [_Candidate(5, 0.9, 1), _Candidate(7, 0.8, 2)]
    keyword = [
        _Candidate(7, keyword_rank=1),
        _Candidate(3, keyword_rank=2),
        _Candidate(9, keyword_rank=3),
    ]
    fused = _fuse(semantic, keyword, "hybrid", 60)
    assert [c.chunk_id for c in fused] == [7, 5, 3, 9]
    assert fused[0].hybrid_score == pytest.approx(1 / 62 + 1 / 61)
    assert (fused[0].semantic_rank, fused[0].keyword_rank) == (2, 1)
    # Equal scores: the better single rank wins, then the lower chunk id.
    tie = _fuse([_Candidate(8, 0.5, 1)], [_Candidate(4, keyword_rank=1)], "hybrid", 60)
    assert [c.chunk_id for c in tie] == [4, 8]
    assert _fuse(semantic, keyword, "semantic", 60) == semantic
    assert _fuse(semantic, keyword, "keyword", 60) == keyword


async def test_top_k_and_document_filter(env: Env) -> None:
    result = await env.service.search("payment", top_k=1)
    assert len(result.results) == 1 and result.total_results > 1
    only_api = await env.service.search("payment error", top_k=10, document_ids=[env.ids["api.md"]])
    assert {r.document_name for r in only_api.results} == {"api.md"}
    assert (await env.service.search("payment", document_ids=[])).results == []


async def test_similarity_threshold(env: Env) -> None:
    strict = RetrievalService(env.db, env.store, env.provider, RetrievalConfig(min_similarity=0.99))
    result = await strict.search("vacation requests team lead", mode="semantic")
    assert result.results == []


async def test_deleted_documents_never_appear(env: Env) -> None:
    env.repo.delete(env.ids["terminal-guide.pdf"])  # vectors are not pruned yet
    for mode in ("semantic", "keyword", "hybrid"):
        result = await env.service.search("payment terminal error 502", mode=mode, top_k=50)
        assert "terminal-guide.pdf" not in {r.document_name for r in result.results}


async def test_reprocessed_documents_do_not_return_old_content(env: Env) -> None:
    env.repo.reset(env.ids["hr.md"], ["processed"])  # reprocessing: old chunks are gone
    result = await env.service.search("vacation requests team lead", top_k=50)
    assert not any("Vacation" in r.content for r in result.results)
    env.add("hr-v2.md", ["Holiday requests are approved by HR."])
    await env.index()
    result = await env.service.search("holiday requests", top_k=3)
    assert result.results[0].document_name == "hr-v2.md"


async def test_hybrid_falls_back_to_keyword_when_the_model_is_missing(env: Env) -> None:
    env.provider.installed.clear()
    result = await env.service.search("ERR_CONNECTION_TIMEOUT")
    assert (result.requested_mode, result.effective_mode) == ("hybrid", "keyword")
    assert result.warnings == ["semantic_unavailable"]
    assert result.results[0].content.startswith("ERR_CONNECTION_TIMEOUT")
    assert all(r.semantic_rank is None and r.hybrid_score is None for r in result.results)
    with pytest.raises(AppError) as exc_info:
        await env.service.search("x", mode="semantic")
    assert (exc_info.value.code, exc_info.value.status_code) == ("semantic_search_unavailable", 503)


async def test_fallback_when_runtime_is_down_or_nothing_is_indexed(tmp_path: Path) -> None:
    env = Env(tmp_path)
    env.add("a.md", ["Gateway ERR_42"])
    result = await env.service.search("ERR_42")  # no index exists yet
    assert result.effective_mode == "keyword" and result.results
    await env.index()
    env.provider.available = False
    assert (await env.service.search("ERR_42")).warnings == ["semantic_unavailable"]


async def test_fallback_without_the_vector_extension(tmp_path: Path) -> None:
    env = Env(tmp_path, vector=False)
    env.add("a.md", ["Gateway ERR_42"])
    result = await env.service.search("ERR_42")
    assert (result.effective_mode, result.warnings) == ("keyword", ["semantic_unavailable"])


async def test_partly_indexed_knowledge_base_is_reported(env: Env) -> None:
    env.add("late.md", ["Not embedded yet."])
    result = await env.service.search("payment")
    assert "index_incomplete" in result.warnings


async def test_empty_knowledge_base(tmp_path: Path) -> None:
    env = Env(tmp_path)
    for mode in ("keyword", "hybrid"):
        result = await env.service.search("anything", mode=mode)
        assert result.results == [] and result.total_results == 0


@pytest.mark.parametrize(
    ("query", "top_k", "code"),
    [
        ("", 5, "empty_query"),
        ("   ", 5, "empty_query"),
        ("x" * 1001, 5, "query_too_long"),
        ("x", 0, "invalid_top_k"),
        ("x", 51, "invalid_top_k"),
    ],
)
async def test_invalid_queries(env: Env, query: str, top_k: int, code: str) -> None:
    with pytest.raises(AppError) as exc_info:
        await env.service.search(query, top_k=top_k)
    assert (exc_info.value.code, exc_info.value.status_code) == (code, 422)


async def test_timings_are_reported(env: Env) -> None:
    result = await env.service.search("payment terminal")
    assert {"embedding_ms", "semantic_ms", "keyword_ms", "fusion_ms"} <= result.timings_ms.keys()
    # Windows' clock can measure a fast search as 0 ms.
    assert result.duration_ms >= 0


def test_keyword_scopes() -> None:
    assert build_query("error 502 terminal", "all") == '"error" AND "502" AND "terminal"'
    assert build_query("error 502 on DEVICE-X200 and SEV1", "identifiers") == (
        '"502" OR "device-x200" OR "sev1"'
    )
    assert build_query("plain words only", "identifiers") is None


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        ("E-502", True),
        ("/api/v1", True),
        ("ERR_TIMEOUT", True),
        ("SEV1", True),
        ("DatabaseConnectionException", True),
        ("HTTP", True),
        ("Printer", False),
        ("ошибка", False),
    ],
)
def test_is_identifier(term: str, expected: bool) -> None:
    assert is_identifier(term) is expected


async def test_hybrid_keyword_evidence_needs_every_word(env: Env) -> None:
    # "terminal" alone appears in several chunks; only a chunk with every word counts.
    result = await env.service.search("restart payment terminal power button", top_k=10)
    keyword_hits = [r for r in result.results if r.keyword_rank]
    assert [r.content for r in keyword_hits] == [
        "Restart the payment terminal with the power button."
    ]
    any_words = await env.service.search(
        "restart payment terminal power button", mode="keyword", top_k=10
    )
    assert len(any_words.results) > 1  # keyword-only mode matches any word


def test_weighted_fusion() -> None:
    semantic = [_Candidate(1, 0.9, 1)]
    keyword = [_Candidate(2, keyword_rank=1)]
    fused = _fuse(semantic, keyword, "hybrid", 60, (1.0, 0.5))
    assert [c.chunk_id for c in fused] == [1, 2]
    assert fused[1].hybrid_score == pytest.approx(0.5 / 61)


async def test_incomplete_warning_can_come_from_the_indexer(env: Env) -> None:
    env.add("late.md", ["Not embedded yet."])
    trusting = RetrievalService(env.db, env.store, env.provider, index_complete=lambda: True)
    assert "index_incomplete" not in (await trusting.search("payment")).warnings
    worried = RetrievalService(env.db, env.store, env.provider, index_complete=lambda: False)
    assert "index_incomplete" in (await worried.search("payment")).warnings


async def test_separate_keyword_query(env: Env) -> None:
    result = await env.service.search(
        "what does it mean (POST /api/v1/payments)",
        top_k=10,
        keyword_query="ERR_CONNECTION_TIMEOUT",
    )
    keyword_hits = [r.content for r in result.results if r.keyword_rank]
    assert keyword_hits and all("ERR_CONNECTION_TIMEOUT" in c for c in keyword_hits)


# Phase 6: disabled documents and collections are enforced in every search mode


async def test_disabled_documents_never_appear(env: Env) -> None:
    env.repo.set_enabled([env.ids["terminal-guide.pdf"]], False)
    for mode in ("semantic", "keyword", "hybrid"):
        result = await env.service.search("payment terminal error 502", mode=mode, top_k=50)
        names = {r.document_name for r in result.results}
        assert "terminal-guide.pdf" not in names and names, mode
    env.repo.set_enabled([env.ids["terminal-guide.pdf"]], True)
    result = await env.service.search("payment terminal error 502", mode="semantic", top_k=50)
    assert "terminal-guide.pdf" in {r.document_name for r in result.results}


async def test_collections_limit_every_search_mode(env: Env) -> None:
    collections = CollectionRepository(env.db)
    tech = collections.create("Technical", "")
    hr = collections.create("HR", "")
    collections.add_documents(tech.id, [env.ids["api.md"], env.ids["devices.md"]])
    collections.add_documents(hr.id, [env.ids["hr.md"]])
    for mode in ("semantic", "keyword", "hybrid"):
        result = await env.service.search(
            "payment error 502 vacation", mode=mode, top_k=50, collection_ids=[tech.id]
        )
        assert {r.document_name for r in result.results} <= {"api.md", "devices.md"}, mode
        assert result.results, mode
    hr_only = await env.service.search(
        "payment terminal error", mode="semantic", top_k=50, collection_ids=[hr.id]
    )
    assert {r.document_name for r in hr_only.results} == {"hr.md"}
    both = await env.service.search("vacation payment", top_k=50, collection_ids=[tech.id, hr.id])
    assert "terminal-guide.pdf" not in {r.document_name for r in both.results}
    assert (await env.service.search("payment", collection_ids=[])).results == []
    # A document disabled inside an allowed collection stays excluded.
    env.repo.set_enabled([env.ids["hr.md"]], False)
    assert (await env.service.search("vacation", collection_ids=[hr.id])).results == []


async def test_small_collection_is_not_crowded_out(tmp_path: Path) -> None:
    """Thousands of nearer chunks outside the collection must not hide its own chunks."""
    environment = Env(tmp_path)
    near = "Error 502 indicates a connection failure between the payment terminal and server."
    for n in range(20):
        environment.add(f"noise-{n}.md", [f"{near} Variant {n}-{i}." for i in range(10)])
    target = environment.add("target.md", ["Gardening tips: water tomatoes in the morning."])
    await environment.index()
    collections = CollectionRepository(environment.db)
    garden = collections.create("Garden", "")
    collections.add_documents(garden.id, [target])
    service = RetrievalService(
        environment.db,
        environment.store,
        environment.provider,
        RetrievalConfig(semantic_candidates=5),
    )
    result = await service.search(near, mode="semantic", collection_ids=[garden.id])
    assert [r.document_name for r in result.results] == ["target.md"]
    # Disabling most nearby documents leaves too few vector-table neighbours; the search
    # falls back to comparing every enabled chunk and still fills its candidates.
    environment.repo.set_enabled([environment.ids[f"noise-{n}" + ".md"] for n in range(19)], False)
    unrestricted = await service.search(near, mode="semantic", top_k=10)
    names = {r.document_name for r in unrestricted.results}
    assert "noise-19.md" in names and not names & {f"noise-{n}.md" for n in range(19)}
