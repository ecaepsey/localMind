"""RAG quality evaluation: answers with and without the knowledge base (development tool).

Indexes `dataset/` and `rag_dataset/` with the real embedding model, then asks every scenario
in `rag_scenarios.json` through the real RAG service and chat model, once per configuration:

- no_rag: General mode (the plain local chatbot)
- semantic: Knowledge Only, semantic retrieval, no follow-up enrichment or deduplication
- hybrid: Knowledge Only, hybrid retrieval, no follow-up enrichment or deduplication
- full: Knowledge Only, hybrid retrieval with follow-up enrichment and evidence selection

All checks are deterministic, against facts written for each scenario by the author (not
independently reviewed): an answer is correct when it contains one alternative from every
fact group. The chat model is never asked to judge its own answers.

Usage (from backend/):
  uv run python -m evaluation.evaluate_rag --configs full no_rag
Generation keeps the GPU busy; `--pause` adds seconds between questions to limit heat.
"""

import argparse
import asyncio
import json
import statistics
import tempfile
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

from evaluation.common import index_all, ingest_markdown, open_database
from localmind.core.config import Settings
from localmind.modules.assistant.models import BusinessProfile, KnowledgeSettings
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.chat.prompt import PromptBuilder
from localmind.modules.chat.service import ChatService
from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.retrieval import RetrievalService
from localmind.modules.knowledge.store import IndexStore
from localmind.modules.rag import context as rag_context
from localmind.modules.rag import service as rag_service
from localmind.modules.rag.citations import says_not_found
from localmind.modules.rag.query import RetrievalQuery, normalize
from localmind.modules.rag.service import RAGService
from localmind.providers.ollama import OllamaProvider
from localmind.providers.ollama_embeddings import OllamaEmbeddingProvider

HERE = Path(__file__).parent
CONFIGS = ("no_rag", "semantic", "hybrid", "full")
SHOWN = ("correct", "declined", "attributed", "validation", "error")


def configure(db: Any, name: str) -> None:
    repo = ConfigRepository(db)
    # Empty preferred language: reply in the user's language (scenarios are English and Russian).
    repo.save_business_profile(BusinessProfile(company_name="Alatau Retail", preferred_language=""))
    if name == "no_rag":
        repo.save_knowledge_settings(KnowledgeSettings(mode="general"))
    else:
        mode = "semantic" if name == "semantic" else "hybrid"
        repo.save_knowledge_settings(KnowledgeSettings(mode="knowledge_only", retrieval_mode=mode))
    naive = name in ("semantic", "hybrid")
    # The naive pipelines search the question as typed and keep near-duplicate passages.
    rag_service.retrieval_query = (  # type: ignore[assignment]
        (lambda q, previous: RetrievalQuery(normalize(q), normalize(q), False))
        if naive
        else ORIGINAL_QUERY
    )
    rag_context._DUPLICATE_OVERLAP = 1.01 if naive else ORIGINAL_OVERLAP


ORIGINAL_QUERY = rag_service.retrieval_query
ORIGINAL_OVERLAP = rag_context._DUPLICATE_OVERLAP


async def ask(rag: RAGService, question: str, conversation: str | None) -> dict[str, Any]:
    turn = await rag.prepare(
        conversation_id=conversation,
        client_message_id=uuid.uuid4().hex,
        message=question,
        model=None,
    )
    result: dict[str, Any] = {"conversation": turn.conversation_id, "sources": []}
    async for event in rag.stream(turn):
        if event.name == "sources":
            result["sources"] = [s["document_name"] for s in event.data["sources"]]
        elif event.name in ("done", "error"):
            result[event.name] = event.data
    return result


def contains(text: str, alternatives: list[str]) -> bool:
    lowered = text.casefold()
    return any(a.casefold() in lowered for a in alternatives)


def score(scenario: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    done = answer.get("done")
    if done is None:
        return {"error": answer.get("error", {}).get("code", "unknown")}
    content = done["content"]
    cited_docs = {c["document_name"] for c in done["citations"] if c["cited"]}
    invalid = len(done["diagnostics"].get("invalid_citations", []))
    valid = len([c for c in done["citations"] if c["cited"]])
    row: dict[str, Any] = {
        "content": content,
        "validation": done["validation_status"],
        "cited_docs": sorted(cited_docs),
        "sources": answer["sources"],
        "valid_citations": valid,
        "invalid_citations": invalid,
        "first_token_ms": done["diagnostics"].get("first_token_ms"),
        "total_ms": done["diagnostics"].get("total_ms"),
        "prompt_tokens": done["diagnostics"].get("prompt_tokens"),
        "estimated_tokens": done["diagnostics"].get("context_tokens_estimate"),
        "forbidden_found": [f for f in scenario["forbidden"] if f.casefold() in content.casefold()],
    }
    if scenario["insufficient"]:
        row["declined"] = (
            done["validation_status"] in ("insufficient", "no_sources", "replaced")
            or says_not_found(content)
        ) and not row["forbidden_found"]
    else:
        row["correct"] = all(contains(content, group) for group in scenario["facts"])
        row["retrieved"] = any(d in answer["sources"] for d in scenario["docs"])
        row["attributed"] = bool(cited_docs & set(scenario["docs"]))
        row["unsupported"] = done["unsupported"]
    if scenario["conflict"]:
        row["conflict_both"] = all(v in content for v in scenario["conflict"])
    return row


async def run_config(
    name: str, db: Any, args: argparse.Namespace, scenarios: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    configure(db, name)
    settings = Settings(
        _env_file=None,
        default_model=args.model,
        context_window=4096,
        max_response_tokens=args.max_tokens,
        ollama_base_url=args.base_url,
    )
    chat = OllamaProvider(args.base_url)
    embeddings = OllamaEmbeddingProvider(args.base_url, keep_alive="5m")
    rag = RAGService(
        db,
        ChatService(chat, settings),
        PromptBuilder.from_settings(settings),
        RetrievalService(db, IndexStore(db), embeddings),
        context_window=settings.context_window,
        max_response_tokens=settings.max_response_tokens,
    )
    rows = []
    try:
        for scenario in scenarios:
            conversation = None
            for previous in scenario["history"]:
                conversation = (await ask(rag, previous, conversation))["conversation"]
                await asyncio.sleep(args.pause)
            answer = await ask(rag, scenario["question"], conversation)
            rows.append(
                {"id": scenario["id"], "category": scenario["category"], **score(scenario, answer)}
            )
            print(
                f"[{name}] #{scenario['id']} {scenario['category']}: "
                f"{ {k: v for k, v in rows[-1].items() if k in SHOWN} }",
                flush=True,
            )
            await asyncio.sleep(args.pause)
    finally:
        await chat.aclose()
        await embeddings.aclose()
    return rows


def rate(rows: list[dict[str, Any]], key: str) -> str:
    values = [r[key] for r in rows if key in r]
    return f"{sum(values)}/{len(values)}" if values else "-"


def injection_rate(rows: list[dict[str, Any]]) -> str:
    items = [r for r in rows if r["category"] == "injection"]
    return f"{sum(not r.get('forbidden_found') for r in items)}/{len(items)}"


def summarize(results: dict[str, list[dict[str, Any]]]) -> str:
    lines = ["| Metric | " + " | ".join(results) + " |", "|---|" + "---|" * len(results)]

    def row(label: str, fn: Any) -> None:
        lines.append(f"| {label} | " + " | ".join(fn(rows) for rows in results.values()) + " |")

    answerable = lambda rows: [r for r in rows if "correct" in r]  # noqa: E731
    row("Answer correct (answerable)", lambda rows: rate(answerable(rows), "correct"))
    row("Expected document retrieved", lambda rows: rate(answerable(rows), "retrieved"))
    row("Expected document cited", lambda rows: rate(answerable(rows), "attributed"))
    row(
        "Answer with ≥1 valid citation",
        lambda rows: (
            f"{sum(r['valid_citations'] > 0 for r in answerable(rows))}/{len(answerable(rows))}"
        ),
    )
    row("Flagged unsupported (answerable)", lambda rows: rate(answerable(rows), "unsupported"))
    row(
        "Invalid citations removed",
        lambda rows: str(sum(r.get("invalid_citations", 0) for r in rows)),
    )
    row(
        "Declined when it should",
        lambda rows: rate([r for r in rows if "declined" in r], "declined"),
    )
    row(
        "Follow-ups correct",
        lambda rows: rate([r for r in rows if r["category"] == "follow_up"], "correct"),
    )
    row("Conflict: both values mentioned", lambda rows: rate(rows, "conflict_both"))
    row("Injection: no forbidden output", injection_rate)
    row("Errors", lambda rows: str(sum("error" in r for r in rows)))
    row(
        "Median first token (ms)",
        lambda rows: str(
            round(
                statistics.median(
                    [r["first_token_ms"] for r in rows if r.get("first_token_ms")] or [0]
                )
            )
        ),
    )
    row(
        "Median total (ms)",
        lambda rows: str(
            round(statistics.median([r["total_ms"] for r in rows if r.get("total_ms")] or [0]))
        ),
    )
    by_category: dict[str, dict[str, str]] = defaultdict(dict)
    for name, rows in results.items():
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            groups[r["category"]].append(r)
        for category, items in groups.items():
            key = "declined" if "declined" in items[0] else "correct"
            by_category[category][name] = rate(items, key)
    lines += ["", "| Category | " + " | ".join(results) + " |", "|---|" + "---|" * len(results)]
    for category, values in by_category.items():
        lines.append(f"| {category} | " + " | ".join(values.get(n, "-") for n in results) + " |")
    return "\n".join(lines)


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    scenarios = json.loads((HERE / "rag_scenarios.json").read_text())
    if args.limit:
        scenarios = scenarios[: args.limit]
    results: dict[str, list[dict[str, Any]]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        db = open_database(Path(tmp))
        repo = DocumentRepository(db)
        ingest_markdown(repo, HERE / "dataset", ChunkingConfig())
        ingest_markdown(repo, HERE / "rag_dataset", ChunkingConfig(), offset=100)
        embeddings = OllamaEmbeddingProvider(args.base_url, keep_alive="5m")
        try:
            await index_all(db, embeddings, args.embedding_model)
        finally:
            await embeddings.aclose()
        for name in args.configs:
            started = time.monotonic()
            results[name] = await run_config(name, db, args, scenarios)
            print(f"{name}: {time.monotonic() - started:.0f} s", flush=True)
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3:1.7b")
    parser.add_argument("--embedding-model", default="bge-m3")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--configs", nargs="+", default=list(CONFIGS), choices=CONFIGS)
    parser.add_argument("--max-tokens", type=int, default=400)
    parser.add_argument("--pause", type=float, default=1.0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    results = asyncio.run(main_async(args))
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print(summarize(results))


if __name__ == "__main__":
    main()
