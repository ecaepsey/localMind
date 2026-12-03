import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

from localmind.core.activity import ActivityTracker
from localmind.db import Database
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.knowledge.indexer import KnowledgeIndexer
from localmind.modules.knowledge.store import IndexStore
from localmind.providers.base import ProviderResponseError
from localmind.providers.fake_embeddings import FakeEmbeddingProvider
from tests.knowledge_helpers import add_document

MODEL = "fake-embed"


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.db = Database(tmp_path / "localmind.db")
        self.db.initialize()
        self.repo = DocumentRepository(self.db)
        self.store = IndexStore(self.db)
        self.provider = FakeEmbeddingProvider(installed=[MODEL])
        self.activity = ActivityTracker()

    def indexer(self, model: str = MODEL, batch_size: int = 2) -> KnowledgeIndexer:
        return KnowledgeIndexer(
            self.store, self.provider, model, batch_size=batch_size, activity=self.activity
        )

    def embedded_texts(self) -> list[str]:
        return [text for call in self.provider.calls for text in call]


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


@pytest.fixture
async def running(env: Env) -> AsyncIterator[KnowledgeIndexer]:
    indexer = env.indexer()
    await indexer.start()
    yield indexer
    await indexer.stop()


async def until(condition: Callable[[], bool], seconds: float = 5) -> None:
    for _ in range(int(seconds / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


async def settle(indexer: KnowledgeIndexer) -> None:
    indexer.notify()
    await asyncio.wait_for(indexer.wait_idle(), 5)


def fully_indexed(env: Env, document_id: str) -> bool:
    index = env.store.active()
    assert index is not None
    progress = env.store.progress(index.id)[document_id]
    return progress.indexed_chunks == progress.total_chunks


async def test_existing_documents_are_indexed_at_start(env: Env) -> None:
    first = add_document(env.repo, ["alpha", "beta", "gamma"])
    second = add_document(env.repo, ["delta"])
    indexer = env.indexer()
    await indexer.start()
    try:
        await asyncio.wait_for(indexer.wait_idle(), 5)
    finally:
        await indexer.stop()
    assert fully_indexed(env, first.id) and fully_indexed(env, second.id)
    assert sorted(env.embedded_texts()) == ["LocalMind", "alpha", "beta", "delta", "gamma"]
    assert indexer.state.model_state == "ready"
    assert [len(call) for call in env.provider.calls[1:]] == [2, 1, 1]  # batches of 2


async def test_new_documents_are_indexed_when_notified(env: Env, running: KnowledgeIndexer) -> None:
    await settle(running)
    document = add_document(env.repo, ["new text"])
    await settle(running)
    assert fully_indexed(env, document.id)


async def test_unchanged_text_is_not_embedded_again(env: Env, running: KnowledgeIndexer) -> None:
    document = add_document(env.repo, ["kept one", "kept two", "old"])
    await settle(running)
    before = env.embedded_texts()
    # Reprocessing replaces the chunks; two keep their text.
    env.repo.reset(document.id, ["processed"])
    redone = add_document(env.repo, ["kept one", "kept two", "changed"])
    await settle(running)
    assert env.embedded_texts()[len(before) :] == ["changed"]
    assert fully_indexed(env, redone.id)
    index = env.store.active()
    assert index is not None
    assert env.store.embedding_count(index.id) == 3  # "old" was pruned


async def test_waits_for_a_missing_model_then_indexes(env: Env) -> None:
    env.provider.installed.clear()
    document = add_document(env.repo, ["text"])
    indexer = env.indexer()
    await indexer.start()
    try:
        await asyncio.wait_for(indexer.wait_idle(), 5)
        assert indexer.state.model_state == "missing"
        assert env.store.active() is None
        [p async for p in env.provider.pull_model(MODEL)]
        await settle(indexer)
    finally:
        await indexer.stop()
    # mypy keeps the "missing" narrowing from above; the state changed meanwhile.
    assert indexer.state.model_state in {"ready"}
    assert fully_indexed(env, document.id)


async def test_unavailable_runtime_pauses_without_failing_documents(env: Env) -> None:
    document = add_document(env.repo, ["text"])
    env.provider.available = False
    indexer = env.indexer()
    await indexer.start()
    try:
        await asyncio.wait_for(indexer.wait_idle(), 5)
        assert indexer.state.model_state == "unavailable"
        env.provider.available = True
        await settle(indexer)
    finally:
        await indexer.stop()
    assert fully_indexed(env, document.id)
    index = env.store.active()
    assert index is not None and env.store.failures(index.id) == {}


async def test_failed_document_is_recorded_skipped_and_retried(
    env: Env, running: KnowledgeIndexer
) -> None:
    await settle(running)
    env.provider.fail_next = ProviderResponseError("Ollama HTTP 500: boom")
    broken = add_document(env.repo, ["broken text"])
    fine = add_document(env.repo, ["fine text"])
    await settle(running)
    index = env.store.active()
    assert index is not None
    failure = env.store.failures(index.id)[broken.id]
    assert (failure.error_code, failure.attempts) == ("embedding_failed", 1)
    assert "boom" not in failure.error_message  # runtime details are not shown to users
    assert fully_indexed(env, fine.id) and not fully_indexed(env, broken.id)
    env.store.clear_failures(broken.id)
    await settle(running)
    assert fully_indexed(env, broken.id)


async def test_wrong_dimension_from_the_model_fails_the_document(
    env: Env, running: KnowledgeIndexer
) -> None:
    await settle(running)
    env.provider.dimension = 8  # the model now returns vectors that do not fit the index
    document = add_document(env.repo, ["text"])
    await settle(running)
    index = env.store.active()
    assert index is not None and index.dimension == 32
    assert env.store.failures(index.id)[document.id].error_code == "embedding_failed"
    assert env.store.embedding_count(index.id) == 0


async def test_interrupted_indexing_resumes_without_duplicates(env: Env) -> None:
    document = add_document(env.repo, [f"chunk {i}" for i in range(10)])
    env.provider.delay = 0.05
    first = env.indexer()
    await first.start()

    def started() -> bool:
        index = env.store.active()
        return index is not None and env.store.progress(index.id)[document.id].indexed_chunks > 0

    await until(started)
    await first.stop()  # the app stops mid-document
    index = env.store.active()
    assert index is not None
    assert 0 < env.store.progress(index.id)[document.id].indexed_chunks < 10
    env.provider.delay = 0
    second = env.indexer()
    await second.start()
    try:
        await asyncio.wait_for(second.wait_idle(), 5)
    finally:
        await second.stop()
    assert fully_indexed(env, document.id)
    assert env.store.embedding_count(index.id) == 10


async def test_document_deleted_during_indexing(env: Env, running: KnowledgeIndexer) -> None:
    await settle(running)
    env.provider.delay = 0.05
    doomed = add_document(env.repo, [f"doomed {i}" for i in range(10)])
    other = add_document(env.repo, ["other"])
    running.notify()
    await until(lambda: running.state.current_document == doomed.id)
    env.repo.delete(doomed.id)
    env.provider.delay = 0
    await settle(running)
    await settle(running)  # an idle pass prunes leftovers
    index = env.store.active()
    assert index is not None
    assert fully_indexed(env, other.id)
    assert doomed.id not in env.store.progress(index.id)
    assert env.store.embedding_count(index.id) == 1


async def test_model_change_builds_a_new_index_then_switches(env: Env) -> None:
    document = add_document(env.repo, ["text one", "text two"])
    old = env.indexer()
    await old.start()
    await asyncio.wait_for(old.wait_idle(), 5)
    await old.stop()
    old_index = env.store.active()
    assert old_index is not None

    env.provider.installed.add("other-embed")
    env.provider.digests["other-embed"] = "sha256:other"
    new = env.indexer(model="other-embed")
    env.provider.delay = 0.05
    await new.start()
    try:
        await until(lambda: env.store.building() is not None)
        # While the new index builds, the old one is still the active one.
        assert env.store.active() == old_index
        env.provider.delay = 0
        await asyncio.wait_for(new.wait_idle(), 5)
    finally:
        await new.stop()
    active = env.store.active()
    assert active is not None and active.model_name == "other-embed"
    assert env.store.get(old_index.id) is None
    assert fully_indexed(env, document.id)


async def test_updated_model_version_gets_a_new_index(env: Env, running: KnowledgeIndexer) -> None:
    add_document(env.repo, ["text"])
    await settle(running)
    first = env.store.active()
    env.provider.digests[MODEL] = "sha256:updated"
    await settle(running)
    await settle(running)
    second = env.store.active()
    assert first is not None and second is not None
    assert second.id != first.id and second.model_digest == "sha256:updated"


async def test_chat_model_as_embedding_model_is_unsupported(env: Env) -> None:
    async def refuse(text: str, model: str) -> list[float]:
        raise ProviderResponseError('Ollama HTTP 400: "qwen3" does not support embeddings')

    env.provider.embed = refuse  # type: ignore[method-assign]
    indexer = env.indexer()
    await indexer.start()
    try:
        await asyncio.wait_for(indexer.wait_idle(), 5)
    finally:
        await indexer.stop()
    assert indexer.state.model_state == "unsupported"
    assert "does not support embeddings" in (indexer.state.detail or "")


async def test_indexing_waits_for_chat(env: Env, running: KnowledgeIndexer) -> None:
    await settle(running)
    env.activity.begin()  # a reply is being generated
    document = add_document(env.repo, ["text"])
    running.notify()
    await asyncio.sleep(0.2)
    assert not fully_indexed(env, document.id)
    env.activity.end()
    await settle(running)
    assert fully_indexed(env, document.id)


async def test_caught_up_flag(env: Env, running: KnowledgeIndexer) -> None:
    await settle(running)
    assert running.state.caught_up
    add_document(env.repo, ["new"])
    running.notify()
    assert not running.state.caught_up
    await settle(running)
    assert running.state.caught_up
