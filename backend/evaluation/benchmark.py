"""Performance benchmark for indexing and search (development tool, not shipped).

For each size it builds a fresh database of synthetic chunks and measures indexing, storage,
query latencies and chat responsiveness during indexing. Sizes marked `vectors` use random
unit vectors instead of the model (search speed only; embedding 50,000 chunks takes hours).

Usage (from backend/):
  uv run python -m evaluation.benchmark                      # light: all-minilm, up to 1,000
  uv run python -m evaluation.benchmark --model bge-m3 --real 100 1000 10000
Needs Ollama with the embedding model (and the chat model for the responsiveness check).
Real-model indexing keeps the CPU/GPU fully busy; on a laptop, keep the sizes small.
"""

import argparse
import asyncio
import json
import math
import os
import platform
import random
import resource
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from evaluation.common import add_chunks, index_all, open_database
from localmind.core.activity import ActivityTracker
from localmind.db import Database
from localmind.modules.documents.chunking import Chunk
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.indexer import KnowledgeIndexer
from localmind.modules.knowledge.retrieval import RetrievalService
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.base import ChatChunk, ChatMessage, GenerationOptions
from localmind.providers.ollama import OllamaProvider
from localmind.providers.ollama_embeddings import OllamaEmbeddingProvider

QUERIES = [
    "how to fix error 502 on the payment terminal",
    "как заменить бумагу в принтере",
    "E-1234",
    "DEVICE-X2500 network settings",
    "резервное копирование базы данных",
    "API rate limit exceeded",
    "battery does not charge",
    "SCN-170",
]
WORDS_EN = (
    "terminal payment printer network server backup error restart cable firmware battery "
    "update customer refund report device scanner database connection timeout service"
).split()
WORDS_RU = (
    "терминал оплата принтер сеть сервер резервная ошибка перезапуск кабель прошивка "
    "аккумулятор обновление клиент возврат отчёт устройство сканер база подключение служба"
).split()
CHUNKS_PER_DOCUMENT = 50


def chunk_text(i: int, rng: random.Random) -> str:
    words = WORDS_RU if i % 2 else WORDS_EN
    sentences = []
    for s in range(12):
        body = " ".join(rng.choice(words) for _ in range(12))
        sentences.append(
            f"{body.capitalize()} E-{1000 + (i * 7 + s) % 9000} DEVICE-X{2000 + i % 997}."
        )
    return " ".join(sentences)


def populate(db: Database, count: int, *, offset: int = 0) -> list[Chunk]:
    rng = random.Random(offset)  # noqa: S311 - reproducible test data
    repo = DocumentRepository(db)
    made: list[Chunk] = []
    for d in range(0, count, CHUNKS_PER_DOCUMENT):
        chunks = []
        for i in range(d, min(d + CHUNKS_PER_DOCUMENT, count)):
            text = chunk_text(offset + i, rng)
            chunks.append(
                Chunk(len(chunks), text, len(text) // 4, 1 + i % 40, 1 + i % 40, ("Manual",))
            )
        add_chunks(repo, f"bench-{offset}-{d}.md", chunks, offset + d)
        made += chunks
    return made


def random_vectors(db: Database, dimension: int, model: str) -> None:
    """Unit vectors (of the model's dimension) for every chunk, stored as a ready index."""
    store = IndexStore(db)
    index = store.create(model, "sha256:random", dimension)
    rng = random.Random(7)  # noqa: S311
    with db.transaction() as conn:
        checksums = [
            r[0] for r in conn.execute("SELECT DISTINCT content_checksum FROM document_chunks")
        ]
    for start in range(0, len(checksums), 1000):
        batch = []
        for checksum in checksums[start : start + 1000]:
            vector = [rng.gauss(0, 1) for _ in range(dimension)]
            batch.append((checksum, vector))
        store.add_embeddings(index, batch)


async def ollama_unload(base_url: str, model: str) -> None:
    async with httpx.AsyncClient(base_url=base_url, timeout=60) as client:
        await client.post("/api/embed", json={"model": model, "input": [], "keep_alive": 0})
        await asyncio.sleep(1)


async def ollama_memory(base_url: str) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=base_url, timeout=10) as client:
        data = (await client.get("/api/ps")).json()
    return {
        m["name"]: {"size": m.get("size"), "size_vram": m.get("size_vram")}
        for m in data.get("models", [])
    }


async def measure_queries(service: RetrievalService) -> dict[str, float]:
    stages: dict[str, list[float]] = {}
    for _ in range(3):
        for query in QUERIES:
            for mode in ("semantic", "keyword", "hybrid"):
                result = await service.search(query, top_k=5, mode=mode)  # type: ignore[arg-type]
                stages.setdefault(f"{mode}_total_ms", []).append(result.duration_ms)
                for key, value in result.timings_ms.items():
                    stages.setdefault(f"{mode}_{key}", []).append(value)
    return {key: round(statistics.median(values), 2) for key, values in stages.items()}


async def chat_first_token(chat: OllamaProvider, model: str) -> float:
    started = time.monotonic()
    messages = [ChatMessage("user", "Скажи привет одним словом.")]
    options = GenerationOptions(num_ctx=2048, max_tokens=16, think=False)
    stream = chat.stream_chat(messages, model, options)
    try:
        async for item in stream:
            if isinstance(item, ChatChunk) and item.content:
                return (time.monotonic() - started) * 1000
    finally:
        await stream.aclose()
    return math.nan


async def bench_size(args: argparse.Namespace, size: int, real: bool) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        db = open_database(Path(tmp))
        populate(db, size)
        provider = OllamaEmbeddingProvider(args.base_url, keep_alive="5m", timeout_seconds=600)
        chat = OllamaProvider(args.base_url)
        row: dict[str, Any] = {"chunks": size, "vectors": "model" if real else "random"}
        try:
            if real:
                await ollama_unload(args.base_url, args.model)
                started = time.monotonic()
                await index_all(db, provider, args.model, batch_size=args.batch_size)
                row["index_seconds"] = round(time.monotonic() - started, 1)
                row["chunks_per_second"] = round(size / row["index_seconds"], 1)
                # Incremental: 1% new chunks; nothing already indexed is embedded again.
                extra = max(1, size // 100)
                populate(db, extra, offset=10_000_000)
                started = time.monotonic()
                await index_all(db, provider, args.model, batch_size=args.batch_size)
                row["incremental_chunks"] = extra
                row["incremental_seconds"] = round(time.monotonic() - started, 1)
                row["ollama_memory"] = await ollama_memory(args.base_url)
            else:
                dimension = len(await provider.embed("dimension", args.model))
                random_vectors(db, dimension, args.model)
            # As in the app, the indexer reports that the index is complete.
            service = RetrievalService(db, IndexStore(db), provider, index_complete=lambda: True)
            if real:
                await ollama_unload(args.base_url, args.model)
                cold = await service.search(QUERIES[0], top_k=5)
                row["cold_query_ms"] = round(cold.duration_ms)
                row["cold_embedding_ms"] = round(cold.timings_ms.get("embedding_ms", 0))
            row.update(await measure_queries(service))
            if real and size == max(args.real) and args.chat_model:
                row["chat_first_token_ms"] = await chat_responsiveness(args, db, provider, chat)
            row["database_mb"] = database_mb(Path(tmp))
            row["process_max_rss_mb"] = round(
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1
            )
        finally:
            await provider.aclose()
            await chat.aclose()
    return row


async def chat_responsiveness(
    args: argparse.Namespace, db: Database, provider: OllamaEmbeddingProvider, chat: OllamaProvider
) -> dict[str, float]:
    """Time to first chat token when idle and while a large batch of new chunks is indexed."""
    await chat_first_token(chat, args.chat_model)  # load the chat model
    idle = [await chat_first_token(chat, args.chat_model) for _ in range(3)]
    populate(db, 400, offset=20_000_000)
    activity = ActivityTracker()
    indexer = KnowledgeIndexer(
        IndexStore(db), provider, args.model, batch_size=args.batch_size, activity=activity
    )
    await indexer.start()
    busy = []
    try:
        await asyncio.sleep(2)
        for _ in range(3):
            activity.begin()  # what the chat endpoint does
            try:
                busy.append(await chat_first_token(chat, args.chat_model))
            finally:
                activity.end()
            await asyncio.sleep(1)
    finally:
        await indexer.stop()
    return {
        "idle_median": round(statistics.median(idle)),
        "indexing_median": round(statistics.median(busy)),
    }


def database_mb(folder: Path) -> float:
    """Database size including the WAL file."""
    return round(sum(f.stat().st_size for f in folder.glob("localmind.db*")) / 1e6, 1)


def hardware() -> dict[str, Any]:
    info: dict[str, Any] = {"platform": platform.platform(), "python": platform.python_version()}
    if platform.system() == "Darwin":
        for key, name in (
            ("machdep.cpu.brand_string", "cpu"),
            ("hw.memsize", "memory_bytes"),
            ("hw.ncpu", "cpus"),
        ):
            info[name] = subprocess.run(  # noqa: S603
                ["/usr/sbin/sysctl", "-n", key], capture_output=True, text=True, check=False
            ).stdout.strip()
    else:
        info["cpus"] = os.cpu_count()
    return info


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    async with httpx.AsyncClient(base_url=args.base_url) as client:
        ollama = (await client.get("/api/version")).json().get("version")
    results = {"hardware": hardware(), "ollama": ollama, "model": args.model, "sizes": []}
    for size in args.real:
        print(f"Indexing {size} chunks with {args.model}…", flush=True)
        results["sizes"].append(await bench_size(args, size, real=True))
        print(json.dumps(results["sizes"][-1], ensure_ascii=False), flush=True)
    for size in args.vectors:
        print(f"Searching {size} chunks with random vectors…", flush=True)
        results["sizes"].append(await bench_size(args, size, real=False))
        print(json.dumps(results["sizes"][-1], ensure_ascii=False), flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="all-minilm")
    parser.add_argument("--chat-model", default="qwen3:1.7b")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--real", type=int, nargs="*", default=[100, 1000])
    parser.add_argument("--vectors", type=int, nargs="*", default=[10000, 50000])
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    results = asyncio.run(main_async(args))
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
