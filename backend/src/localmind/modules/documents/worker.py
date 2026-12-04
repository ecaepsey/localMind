"""Background document processing inside the application process.

The `documents` table is the queue: `uploaded` documents wait, a dispatcher claims them
atomically and runs up to `concurrency` jobs at once, each in a child process with a time
limit. Results are saved only for the job's generation (see repository.py), so a document
that was reset or deleted meanwhile is never overwritten. At startup, jobs interrupted by the
previous shutdown are queued again and leftover files are swept.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.formats import FORMATS_BY_MIME_TYPE, DocumentFormat
from localmind.modules.documents.isolation import run_isolated
from localmind.modules.documents.models import Document
from localmind.modules.documents.pipeline import ProcessedFile, ProcessingFailure
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.documents.storage import DocumentStorage
from localmind.modules.jobs.control import ProcessingControl

logger = logging.getLogger(__name__)

Runner = Callable[
    [Path, DocumentFormat, ChunkingConfig, float], Awaitable[ProcessedFile | ProcessingFailure]
]


class DocumentProcessor:
    def __init__(
        self,
        repository: DocumentRepository,
        storage: DocumentStorage,
        config: ChunkingConfig,
        *,
        concurrency: int = 1,
        time_limit: float = 300.0,
        runner: Runner = run_isolated,
        control: ProcessingControl | None = None,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.config = config
        self.time_limit = time_limit
        self._runner = runner
        self.control = control or ProcessingControl()
        self._slots = asyncio.Semaphore(concurrency)
        self._wake = asyncio.Event()
        self._dispatcher: asyncio.Task[None] | None = None
        self._jobs: dict[str, asyncio.Task[None]] = {}
        # Called after a document's chunks were saved (e.g. to start indexing them).
        self.on_processed: Callable[[], None] | None = None

    async def start(self) -> None:
        requeued = await asyncio.to_thread(self.repository.requeue_interrupted)
        if requeued:
            logger.info("Requeued %d interrupted document job(s)", requeued)
        ids = await asyncio.to_thread(self.repository.ids)
        await asyncio.to_thread(self.storage.sweep, ids)
        self._dispatcher = asyncio.create_task(self._dispatch(), name="document-dispatcher")

    async def stop(self) -> None:
        tasks = [*self._jobs.values(), *([self._dispatcher] if self._dispatcher else [])]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._dispatcher = None

    def notify(self) -> None:
        """New work is queued (upload, retry or reprocess)."""
        self._wake.set()

    async def cancel(self, document_id: str) -> None:
        """Stop a running job for the document, if any (its child process is killed)."""
        task = self._jobs.get(document_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def is_running(self, document_id: str) -> bool:
        return document_id in self._jobs

    async def wait_idle(self) -> None:
        """Wait until nothing is queued or running (used by tests and shutdown checks)."""
        while True:
            stats = await asyncio.to_thread(self.repository.stats)
            if not stats.uploaded and not stats.processing and not self._jobs:
                return
            await asyncio.sleep(0.02)

    async def _dispatch(self) -> None:
        while True:
            await self.control.wait_resumed()
            await self._slots.acquire()
            if self.control.paused:  # paused while waiting for a free slot
                self._slots.release()
                continue
            # Clear before looking, so a notify() during the lookup is not lost.
            self._wake.clear()
            try:
                document = await asyncio.to_thread(self.repository.claim_next)
            except Exception:
                self._slots.release()
                logger.exception("Could not read the document queue")
                await asyncio.sleep(1)
                continue
            if document is None:
                self._slots.release()
                await self._wake.wait()
                continue
            if self.control.paused:
                # Paused while the document was being claimed: put it back untouched.
                await asyncio.to_thread(self.repository.unclaim, document.id, document.generation)
                self._slots.release()
                continue
            # A reprocess can requeue a document whose old job is still stopping.
            await self.cancel(document.id)
            self._jobs[document.id] = asyncio.create_task(
                self._run(document), name=f"document-{document.id}"
            )

    async def _run(self, document: Document) -> None:
        started = time.monotonic()
        try:
            result = await self._process(document)
            if isinstance(result, ProcessedFile):
                saved = await asyncio.to_thread(
                    self.repository.complete,
                    document.id,
                    document.generation,
                    chunks=result.chunks,
                    page_count=result.page_count,
                    text_preview=result.text_preview,
                    chunking_config=self.config.to_json(),
                )
                outcome = f"processed, {len(result.chunks)} chunks"
                if saved and self.on_processed is not None:
                    self.on_processed()
            else:
                saved = await asyncio.to_thread(
                    self.repository.fail,
                    document.id,
                    document.generation,
                    result.code,
                    result.message,
                )
                outcome = f"failed ({result.code})"
            logger.info(
                "Document %s %s in %.1f s%s",
                document.id,
                outcome,
                time.monotonic() - started,
                "" if saved else "; result discarded (document changed or deleted)",
            )
        except asyncio.CancelledError:
            logger.info("Document %s job cancelled", document.id)
            raise
        except Exception:
            logger.exception("Document %s job failed unexpectedly", document.id)
            await asyncio.to_thread(
                self.repository.fail,
                document.id,
                document.generation,
                "processing_failed",
                "The document could not be processed.",
            )
        finally:
            if self._jobs.get(document.id) is asyncio.current_task():
                del self._jobs[document.id]
            self._slots.release()

    async def _process(self, document: Document) -> ProcessedFile | ProcessingFailure:
        info = FORMATS_BY_MIME_TYPE.get(document.mime_type)
        if info is None:
            return ProcessingFailure("unsupported_file_type", "This file type is not supported.")
        try:
            path = self.storage.path(document.storage_path)
        except ValueError:
            return ProcessingFailure("file_missing", "The stored file is missing.")
        if not path.is_file():
            return ProcessingFailure("file_missing", "The stored file is missing.")
        return await self._runner(path, info.format, self.config, self.time_limit)
