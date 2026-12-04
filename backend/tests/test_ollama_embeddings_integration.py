"""Opt-in tests against a real Ollama embedding model: `uv run pytest -m integration`.

Uses LOCALMIND_OLLAMA_BASE_URL and LOCALMIND_TEST_EMBEDDING_MODEL. The default is the small
English-only all-minilm (46 MB), so the tests stay light; the multilingual check runs only with
a multilingual model such as bge-m3. Skipped when the model is not installed, so the ordinary
test run never downloads anything.
"""

import asyncio
import ipaddress
import os
import socket
from pathlib import Path

import pytest

from localmind.db import Database
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.indexer import KnowledgeIndexer
from localmind.modules.knowledge.retrieval import RetrievalService
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.base import ModelNotFound
from localmind.providers.ollama_embeddings import OllamaEmbeddingProvider
from tests.knowledge_helpers import add_document

pytestmark = pytest.mark.integration

BASE_URL = os.environ.get("LOCALMIND_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("LOCALMIND_TEST_EMBEDDING_MODEL", "all-minilm")
MULTILINGUAL = {"bge-m3", "paraphrase-multilingual"}


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norms: float = sum(x * x for x in a) ** 0.5 * sum(y * y for y in b) ** 0.5
    return dot / norms


async def require_model(provider: OllamaEmbeddingProvider) -> None:
    if not (await provider.get_model_info(MODEL)).installed:
        pytest.skip(f"{MODEL} is not installed")


async def test_real_embeddings() -> None:
    provider = OllamaEmbeddingProvider(BASE_URL)
    try:
        await require_model(provider)
        question, answer, other = await provider.embed_batch(
            [
                "How do I replace the paper roll in the printer?",
                "Open the printer cover and insert a new roll of paper.",
                "Quarterly revenue grew by twelve percent.",
            ],
            MODEL,
        )
        assert len(question) == len(answer) == len(other) > 0
        assert cosine(question, answer) > cosine(question, other) + 0.1
        assert len(await provider.embed("single", MODEL)) == len(question)
        with pytest.raises(ModelNotFound):
            await provider.embed("x", "no-such-embedding-model")
    finally:
        await provider.aclose()


async def test_real_embeddings_are_multilingual() -> None:
    if MODEL.split(":")[0] not in MULTILINGUAL:
        pytest.skip(f"{MODEL} is not multilingual")
    provider = OllamaEmbeddingProvider(BASE_URL)
    try:
        await require_model(provider)
        en, ru, other = await provider.embed_batch(
            [
                "How do I replace the paper roll in the printer?",
                "Как заменить рулон бумаги в принтере?",
                "Quarterly revenue grew by twelve percent.",
            ],
            MODEL,
        )
        assert cosine(en, ru) > cosine(en, other) + 0.2
    finally:
        await provider.aclose()


@pytest.fixture
def loopback_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any connection that leaves this machine: indexing and search must be offline."""
    real_connect = socket.socket.connect

    def connect(self: socket.socket, address: object) -> None:
        host = address[0] if isinstance(address, tuple) else str(address)
        if not ipaddress.ip_address(socket.gethostbyname(str(host))).is_loopback:
            raise AssertionError(f"non-local connection attempted to {host}")
        real_connect(self, address)  # type: ignore[arg-type]

    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.mark.usefixtures("loopback_only")
async def test_real_index_and_hybrid_search(tmp_path: Path) -> None:
    provider = OllamaEmbeddingProvider(BASE_URL)
    try:
        await require_model(provider)
        db = Database(tmp_path / "localmind.db")
        db.initialize()
        repo = DocumentRepository(db)
        add_document(
            repo,
            [
                "Error E-502 on the terminal means the host connection failed.",
                "Employees get 24 vacation days per year.",
            ],
            name="manual.md",
        )
        indexer = KnowledgeIndexer(IndexStore(db), provider, MODEL)
        await indexer.start()
        try:
            await asyncio.wait_for(indexer.wait_idle(), 120)
        finally:
            await indexer.stop()
        service = RetrievalService(db, IndexStore(db), provider)
        result = await service.search("terminal cannot connect to the server", top_k=1)
        assert result.effective_mode == "hybrid"
        assert "E-502" in result.results[0].content
    finally:
        await provider.aclose()


CHAT_MODEL = os.environ.get("LOCALMIND_TEST_MODEL", "qwen3:0.6b")


@pytest.mark.usefixtures("loopback_only")
async def test_real_rag_answer_offline(tmp_path: Path) -> None:
    """The whole pipeline (retrieval, generation, citations) with only local connections."""
    from localmind.core.config import Settings
    from localmind.modules.assistant.models import BusinessProfile, KnowledgeSettings
    from localmind.modules.assistant.repository import ConfigRepository
    from localmind.modules.chat.prompt import PromptBuilder
    from localmind.modules.chat.service import ChatService
    from localmind.modules.rag.service import RAGService
    from localmind.providers.ollama import OllamaProvider

    embeddings = OllamaEmbeddingProvider(BASE_URL)
    chat = OllamaProvider(BASE_URL)
    try:
        await require_model(embeddings)
        db = Database(tmp_path / "localmind.db")
        db.initialize()
        add_document(
            DocumentRepository(db),
            ["Error E-502 on the terminal means the host connection failed. Restart the router."],
            name="manual.md",
        )
        indexer = KnowledgeIndexer(IndexStore(db), embeddings, MODEL)
        await indexer.start()
        try:
            await asyncio.wait_for(indexer.wait_idle(), 120)
        finally:
            await indexer.stop()
        config = ConfigRepository(db)
        config.save_business_profile(BusinessProfile(preferred_language="English"))
        config.save_knowledge_settings(KnowledgeSettings())
        settings = Settings(_env_file=None, default_model=CHAT_MODEL, max_response_tokens=200)
        rag = RAGService(
            db,
            ChatService(chat, settings),
            PromptBuilder.from_settings(settings),
            RetrievalService(db, IndexStore(db), embeddings),
            context_window=settings.context_window,
            max_response_tokens=settings.max_response_tokens,
        )
        turn = await rag.prepare(
            conversation_id=None,
            client_message_id="i1",
            message="What does error E-502 mean?",
            model=None,
        )
        events = [e async for e in rag.stream(turn)]
        done = next(e.data for e in events if e.name == "done")
        assert any(e.name == "sources" for e in events)
        assert done["content"].strip()
        assert done["citations"][0]["document_name"] == "manual.md"
    finally:
        await embeddings.aclose()
        await chat.aclose()
