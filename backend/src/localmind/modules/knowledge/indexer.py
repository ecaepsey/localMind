"""Background indexing: embeds the chunks of processed documents into the vector index.

Work is derived from the data, not from a job queue: a document needs indexing while some of
its chunks have no embedding in the target index (`IndexStore.next_document`). New
documents, documents from before Phase 4, interrupted runs and reprocessed documents are
therefore all picked up the same way, and progress survives restarts at batch granularity.

The target index belongs to the configured embedding model and its installed version
(digest). While a new model's index is built, the previous one keeps serving searches; it is
replaced only when nothing is left to index.
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

from localmind.core.activity import ActivityTracker
from localmind.modules.jobs.control import ProcessingControl
from localmind.modules.knowledge.models import EmbeddingIndex
from localmind.modules.knowledge.store import IncompatibleVectorError, IndexStore
from localmind.providers.base import ModelNotFound, ProviderError, ProviderUnavailable
from localmind.providers.embeddings import EmbeddingProvider

logger = logging.getLogger(__name__)

ModelState = Literal["checking", "ready", "missing", "unavailable", "unsupported"]

# Text used to measure an unknown model's embedding dimension.
_DIMENSION_PROBE = "LocalMind"
_UNAVAILABLE_RETRY_SECONDS = 15.0
_IDLE_RECHECK_SECONDS = 60.0
# Longest a batch waits for chat to finish before running anyway.
_MAX_YIELD_SECONDS = 30.0


@dataclass
class IndexerState:
    model: str
    model_state: ModelState = "checking"
    detail: str | None = None
    current_document: str | None = None
    batches: int = 0
    embedded_chunks: int = 0
    # Most recent batch duration, for diagnostics.
    last_batch_ms: float | None = None
    # True once nothing is left to index in the active index (until the next change).
    caught_up: bool = False


class KnowledgeIndexer:
    def __init__(
        self,
        store: IndexStore,
        provider: EmbeddingProvider,
        model: str,
        *,
        batch_size: int = 8,
        activity: ActivityTracker | None = None,
        control: ProcessingControl | None = None,
    ) -> None:
        self.store = store
        self.provider = provider
        self.model = model
        self.batch_size = batch_size
        self.activity = activity or ActivityTracker()
        self.control = control or ProcessingControl()
        self.state = IndexerState(model=model)
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._idle = asyncio.Event()

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="knowledge-indexer")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def notify(self) -> None:
        """Something changed: a document was processed or deleted, a model was installed."""
        self.state.caught_up = False
        self._idle.clear()
        self._wake.set()

    async def wait_idle(self) -> None:
        """Wait until the indexer has nothing left to do (tests and benchmarks)."""
        await self._idle.wait()

    async def target_index(self) -> EmbeddingIndex | None:
        """The index for the configured model, created if the model is installed and no
        index exists for it. None when the model cannot be used now (see `state`)."""
        try:
            info = await self.provider.get_model_info(self.model)
        except ProviderUnavailable:
            self._set_model_state("unavailable", "The AI runtime is not reachable.")
            return None
        except ProviderError as exc:
            self._set_model_state("unavailable", str(exc))
            return None
        if not info.installed:
            self._set_model_state("missing", None)
            return None
        digest = info.digest or ""
        building, active = await asyncio.to_thread(
            lambda: (self.store.building(), self.store.active())
        )
        for index in (building, active):
            if index and index.model_name == self.model and index.model_digest == digest:
                self._set_model_state("ready", None)
                return index
        try:
            dimension = len(await self.provider.embed(_DIMENSION_PROBE, self.model))
        except ModelNotFound:
            self._set_model_state("missing", None)
            return None
        except ProviderUnavailable:
            self._set_model_state("unavailable", "The AI runtime is not reachable.")
            return None
        except ProviderError as exc:
            # For example a chat model configured as the embedding model.
            self._set_model_state("unsupported", str(exc))
            return None
        if building is not None:
            # A rebuild for a model that is no longer configured.
            await asyncio.to_thread(self.store.discard, building.id)
        index = await asyncio.to_thread(self.store.create, self.model, digest, dimension)
        logger.info(
            "Created %s embedding index %d for %s (%d dimensions)",
            index.status,
            index.id,
            self.model,
            dimension,
        )
        self._set_model_state("ready", None)
        return index

    def _set_model_state(self, state: ModelState, detail: str | None) -> None:
        if state != self.state.model_state:
            logger.info("Embedding model %s: %s", self.model, state)
        self.state.model_state = state
        self.state.detail = detail

    async def _run(self) -> None:
        while True:
            self._wake.clear()
            try:
                delay = await self._step()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Indexing step failed")
                delay = _UNAVAILABLE_RETRY_SECONDS
            if delay is None:
                continue
            self._idle.set()
            try:
                await asyncio.wait_for(self._wake.wait(), delay)
            except TimeoutError:
                pass

    async def _step(self) -> float | None:
        """Do one unit of work. Returns None to continue at once, or how long to wait."""
        if self.control.paused:
            self._idle.set()
            await self.control.wait_resumed()
            self._idle.clear()
        index = await self.target_index()
        if index is None:
            return (
                _UNAVAILABLE_RETRY_SECONDS
                if self.state.model_state == "unavailable"
                else _IDLE_RECHECK_SECONDS
            )
        document_id = await asyncio.to_thread(self.store.next_document, index.id)
        if document_id is None:
            if index.status == "building":
                await asyncio.to_thread(self.store.activate, index.id)
                logger.info("Embedding index %d is complete and now active", index.id)
                return None
            pruned = await asyncio.to_thread(self.store.prune, index.id)
            if pruned:
                logger.info("Removed %d unused embeddings", pruned)
            self.state.caught_up = True
            return _IDLE_RECHECK_SECONDS
        await self._index_document(index, document_id)
        return None

    async def _index_document(self, index: EmbeddingIndex, document_id: str) -> None:
        self.state.current_document = document_id
        started = time.monotonic()
        count = 0
        try:
            while True:
                if self.control.paused:
                    break  # the document is picked up again after resuming
                await self.activity.wait_idle(_MAX_YIELD_SECONDS)
                pending = await asyncio.to_thread(
                    self.store.pending_chunks, index.id, document_id, self.batch_size
                )
                if not pending:
                    break
                batch_started = time.monotonic()
                try:
                    vectors = await self.provider.embed_batch(
                        [p.content for p in pending], self.model
                    )
                    await asyncio.to_thread(
                        self.store.add_embeddings,
                        index,
                        [(p.content_checksum, v) for p, v in zip(pending, vectors, strict=True)],
                    )
                except (ProviderUnavailable, ModelNotFound):
                    # Not the document's fault: the next step re-checks the model.
                    raise _Interrupted from None
                except (ProviderError, IncompatibleVectorError) as exc:
                    await asyncio.to_thread(
                        self.store.record_failure,
                        document_id,
                        index.id,
                        "embedding_failed",
                        _failure_message(exc),
                    )
                    logger.warning(
                        "Indexing document %s failed: %s", document_id, type(exc).__name__
                    )
                    return
                count += len(pending)
                self.state.batches += 1
                self.state.embedded_chunks += len(pending)
                self.state.last_batch_ms = (time.monotonic() - batch_started) * 1000
            if count:
                logger.info(
                    "Indexed document %s: %d chunks in %.1f s",
                    document_id,
                    count,
                    time.monotonic() - started,
                )
        except _Interrupted:
            logger.info("Indexing paused: embedding model or runtime unavailable")
        finally:
            self.state.current_document = None


class _Interrupted(Exception):
    pass


def _failure_message(exc: Exception) -> str:
    if isinstance(exc, IncompatibleVectorError):
        return "The embedding model returned vectors that do not fit the index."
    return "The embedding model could not process this document."
