"""Search speed when it is limited to collections or some documents are disabled (Phase 6,
development tool, not shipped).

Builds a database of synthetic chunks with random unit vectors of the model's dimension
(search speed does not depend on which model made the vectors, so no model runs and the
machine stays cool), puts growing shares of the documents into collections, and measures
semantic and hybrid search restricted to them. Every result is checked to be in scope.

Usage (from backend/):
  uv run python -m evaluation.benchmark_scope --chunks 50000 --dimension 1024
"""

import argparse
import asyncio
import statistics
import tempfile
import time
from pathlib import Path

from evaluation.benchmark import QUERIES, populate, random_vectors
from evaluation.common import open_database
from localmind.modules.collections.repository import CollectionRepository
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.retrieval import RetrievalService
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.fake_embeddings import FakeEmbeddingProvider

MODEL = "bench-random"
SHARES = (0.01, 0.1, 0.5, 1.0)


async def measure(
    service: RetrievalService, mode: str, collections: list[str] | None, allowed: set[str] | None
) -> dict[str, float]:
    totals, semantic = [], []
    for _ in range(3):
        for query in QUERIES:
            result = await service.search(
                query,
                top_k=5,
                mode=mode,
                collection_ids=collections,  # type: ignore[arg-type]
            )
            if allowed is not None:
                assert {r.document_id for r in result.results} <= allowed, "result out of scope"
            totals.append(result.duration_ms)
            if "semantic_ms" in result.timings_ms:
                semantic.append(result.timings_ms["semantic_ms"])
    return {
        "total_ms": round(statistics.median(totals), 1),
        "vector_ms": round(statistics.median(semantic), 1) if semantic else 0.0,
    }


async def main_async(args: argparse.Namespace) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = open_database(Path(tmp))
        started = time.monotonic()
        populate(db, args.chunks)
        random_vectors(db, args.dimension, MODEL)
        print(f"Built {args.chunks} chunks in {time.monotonic() - started:.0f} s", flush=True)
        repo, collections = DocumentRepository(db), CollectionRepository(db)
        documents = sorted(repo.ids())
        provider = FakeEmbeddingProvider(installed=[MODEL], dimension=args.dimension)
        service = RetrievalService(db, IndexStore(db), provider)

        rows = [
            (
                "no restriction",
                await measure(service, "semantic", None, None),
                await measure(service, "hybrid", None, None),
            )
        ]
        for share in SHARES:
            members = documents[: max(1, int(len(documents) * share))]
            collection = collections.create(f"share-{share}", "")
            collections.add_documents(collection.id, members)
            allowed = set(members)
            rows.append(
                (
                    f"collection with {share:.0%} of documents",
                    await measure(service, "semantic", [collection.id], allowed),
                    await measure(service, "hybrid", [collection.id], allowed),
                )
            )
        disabled = documents[: len(documents) * 9 // 10]
        repo.set_enabled(disabled, False)
        rows.append(
            (
                "90% of documents disabled",
                await measure(service, "semantic", None, None),
                await measure(service, "hybrid", None, None),
            )
        )

    print(f"\n{args.chunks} chunks, {args.dimension} dimensions, median of {3 * len(QUERIES)}")
    print("| Scope | Semantic total | Vector part | Hybrid total |")
    print("|---|---|---|---|")
    for name, semantic, hybrid in rows:
        print(
            f"| {name} | {semantic['total_ms']} ms | {semantic['vector_ms']} ms | "
            f"{hybrid['total_ms']} ms |"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunks", type=int, default=50_000)
    parser.add_argument("--dimension", type=int, default=1024)
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
