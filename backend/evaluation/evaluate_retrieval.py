"""Retrieval quality evaluation on the synthetic dataset in `dataset/` with `queries.json`.

Indexes the dataset with a real embedding model through Ollama into a temporary database,
runs every query in semantic, keyword and hybrid mode, and reports Recall@k, MRR, results
per category and the similarity of unrelated queries (to calibrate a threshold).

Usage (from backend/): uv run python -m evaluation.evaluate_retrieval [--model bge-m3]
A result counts as relevant when it comes from an expected document and contains the
expected text, so the labels survive changes to chunk boundaries.
"""

import argparse
import asyncio
import json
import statistics
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from evaluation.common import (
    add_chunks,
    distractor_documents,
    index_all,
    ingest_markdown,
    open_database,
)
from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.retrieval import (
    RetrievalConfig,
    RetrievalService,
    RetrievedChunk,
    SearchMode,
)
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.ollama_embeddings import OllamaEmbeddingProvider

HERE = Path(__file__).parent
MODES: list[SearchMode] = ["semantic", "keyword", "hybrid"]


def first_relevant(results: list[RetrievedChunk], relevant: list[list[str]]) -> int | None:
    for rank, chunk in enumerate(results, 1):
        if any(chunk.document_name == doc and text in chunk.content for doc, text in relevant):
            return rank
    return None


async def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    queries = json.loads((HERE / "queries.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        db = open_database(Path(tmp))
        repo = DocumentRepository(db)
        config = ChunkingConfig(args.chunk_target, args.chunk_overlap, args.chunk_max)
        chunks = ingest_markdown(repo, HERE / "dataset", config)
        for n, (name, distractors) in enumerate(distractor_documents(args.distractors)):
            add_chunks(repo, name, distractors, 1000 + n)
            chunks += len(distractors)
        provider = OllamaEmbeddingProvider(args.base_url, keep_alive="5m")
        try:
            await index_all(db, provider, args.model)
            configs = [
                RetrievalConfig(
                    semantic_candidates=candidates,
                    keyword_candidates=candidates,
                    rrf_k=rrf_k,
                    keyword_weight=weight,
                    hybrid_keyword_scope=scope,
                )
                for candidates in args.candidates
                for rrf_k in args.rrf_k
                for weight in args.keyword_weight
                for scope in args.scope
            ]
            runs = []
            for config in configs:
                service = RetrievalService(db, IndexStore(db), provider, config)
                runs.append({"config": config, "rows": await run_queries(service, queries, args.k)})
        finally:
            await provider.aclose()
    return {"chunks": chunks, "runs": runs, "k": args.k, "model": args.model}


async def run_queries(
    service: RetrievalService, queries: list[dict[str, Any]], k: int
) -> list[dict[str, Any]]:
    rows = []
    for q in queries:
        row: dict[str, Any] = {**q, "ranks": {}, "counts": {}, "top_similarity": None}
        for mode in MODES:
            result = await service.search(q["query"], top_k=k, mode=mode)
            row["ranks"][mode] = first_relevant(result.results, q["relevant"])
            row["counts"][mode] = len(result.results)
            if mode == "semantic" and result.results:
                row["top_similarity"] = result.results[0].semantic_score
        rows.append(row)
    return rows


def metrics(rows: list[dict[str, Any]], mode: SearchMode) -> tuple[float, float, float]:
    ranks = [r["ranks"][mode] for r in rows if r["relevant"]]
    return (
        sum(x is not None for x in ranks) / len(ranks),
        sum(1 / x for x in ranks if x) / len(ranks),
        sum(x == 1 for x in ranks) / len(ranks),
    )


def grid_report(data: dict[str, Any]) -> str:
    k = data["k"]
    lines = [
        f"| Keyword scope | Candidates | RRF k | Keyword weight | Hybrid Recall@{k} | "
        "Hybrid MRR | Hybrid rank 1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for run in data["runs"]:
        c = run["config"]
        recall, mrr, top1 = metrics(run["rows"], "hybrid")
        lines.append(
            f"| {c.hybrid_keyword_scope} | {c.semantic_candidates} | {c.rrf_k} | "
            f"{c.keyword_weight} | {recall:.2f} | "
            f"{mrr:.2f} | {top1:.2f} |"
        )
    return "\n".join(lines)


def report(data: dict[str, Any], run: dict[str, Any]) -> str:
    rows, k = run["rows"], data["k"]
    answerable = [r for r in rows if r["relevant"]]
    unrelated = [r for r in rows if not r["relevant"]]
    lines = [
        f"Model {data['model']}, {data['chunks']} chunks, {len(answerable)} answerable and "
        f"{len(unrelated)} unrelated queries, k={k}.",
        "",
        f"| Mode | Recall@{k} | MRR@{k} | Rank 1 |",
        "|---|---|---|---|",
    ]
    for mode in MODES:
        recall, mrr, top1 = metrics(rows, mode)
        lines.append(f"| {mode} | {recall:.2f} | {mrr:.2f} | {top1:.2f} |")

    lines += ["", f"Recall@{k} by category (semantic / keyword / hybrid):", ""]
    lines += ["| Category | Queries | Semantic | Keyword | Hybrid |", "|---|---|---|---|---|"]
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in answerable:
        by_category[r["category"]].append(r)
    for category, items in by_category.items():
        cells = [f"{sum(r['ranks'][m] is not None for r in items)}/{len(items)}" for m in MODES]
        lines.append(f"| {category} | {len(items)} | " + " | ".join(cells) + " |")

    related_top = [r["top_similarity"] for r in answerable if r["top_similarity"] is not None]
    unrelated_top = [r["top_similarity"] for r in unrelated if r["top_similarity"] is not None]
    lines += [
        "",
        "Top-1 semantic similarity:",
        f"- answerable queries: min {min(related_top):.3f}, median "
        f"{statistics.median(related_top):.3f}, max {max(related_top):.3f}",
        f"- unrelated queries: min {min(unrelated_top):.3f}, max {max(unrelated_top):.3f}",
        "- results returned for unrelated queries (semantic / keyword / hybrid): "
        + " / ".join(str(sum(r["counts"][m] for r in unrelated)) for m in MODES),
        "",
        "Misses (query → rank per mode):",
    ]
    for r in answerable:
        if any(r["ranks"][m] is None for m in MODES):
            ranks = ", ".join(f"{m} {r['ranks'][m] or '-'}" for m in MODES)
            lines.append(f"- #{r['id']} {r['category']}: {r['query']!r} → {ranks}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="bge-m3")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--candidates", type=int, nargs="+", default=[20])
    parser.add_argument("--rrf-k", type=int, nargs="+", default=[60])
    parser.add_argument("--keyword-weight", type=float, nargs="+", default=[1.0])
    parser.add_argument(
        "--scope", nargs="+", default=["any"], choices=["any", "all", "identifiers"]
    )
    parser.add_argument("--chunk-target", type=int, default=400)
    parser.add_argument("--chunk-overlap", type=int, default=50)
    parser.add_argument("--chunk-max", type=int, default=512)
    parser.add_argument(
        "--distractors", type=int, default=0, help="add this many look-alike catalog chunks"
    )
    parser.add_argument("--json", type=Path, help="also write raw results here")
    args = parser.parse_args()
    data = asyncio.run(evaluate(args))
    if args.json:
        args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=repr))
    if len(data["runs"]) > 1:
        print(grid_report(data))
    else:
        print(report(data, data["runs"][0]))


if __name__ == "__main__":
    main()
