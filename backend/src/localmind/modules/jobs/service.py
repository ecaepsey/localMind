"""Processing jobs: one view over document extraction and knowledge indexing.

There is no separate job table: extraction state is the documents' status (the queue since
Phase 3) and indexing state is derived from the index (Phase 4). This module only reads both
and offers the bulk controls.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from localmind.modules.documents.models import Document, DocumentStatus
from localmind.modules.documents.repository import CANCELLED
from localmind.modules.documents.service import DocumentService
from localmind.modules.jobs.control import ProcessingControl
from localmind.modules.knowledge.service import KnowledgeService

JobStage = Literal["extraction", "indexing"]
JobStatus = Literal["queued", "running", "failed", "cancelled", "waiting_for_model"]
# Most job rows returned; totals always count everything.
MAX_JOBS = 500


@dataclass(frozen=True, slots=True)
class Job:
    document_id: str
    filename: str
    stage: JobStage
    status: JobStatus
    progress: float | None
    error_code: str | None
    error_message: str | None
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class JobsOverview:
    paused: bool
    extraction: dict[JobStatus, int]
    indexing: dict[JobStatus, int]
    # Documents fully processed and indexed, of all processed documents.
    indexed_documents: int
    processed_documents: int
    jobs: list[Job]


class JobsService:
    def __init__(
        self, documents: DocumentService, knowledge: KnowledgeService, control: ProcessingControl
    ) -> None:
        self.documents = documents
        self.knowledge = knowledge
        self.control = control

    async def overview(self) -> JobsOverview:
        pending = await asyncio.to_thread(self._unfinished_documents)
        indexing = await self.knowledge.document_indexing()
        names = await asyncio.to_thread(self._names, list(indexing))
        jobs: list[Job] = []
        extraction_counts: dict[JobStatus, int] = {}
        for d in pending:
            status: JobStatus = {
                "uploaded": "queued",
                "processing": "running",
            }.get(d.status, "cancelled" if d.error_code == CANCELLED else "failed")  # type: ignore[assignment]
            extraction_counts[status] = extraction_counts.get(status, 0) + 1
            jobs.append(
                Job(
                    d.id,
                    d.original_filename,
                    "extraction",
                    status,
                    None,
                    d.error_code,
                    d.error_message,
                    d.updated_at,
                )
            )
        indexing_counts: dict[JobStatus, int] = {}
        indexed = 0
        for document_id, item in indexing.items():
            if item.status == "indexed":
                indexed += 1
                continue
            mapped: JobStatus | None = {
                "queued": "queued",
                "indexing": "running",
                "failed": "failed",
                "waiting_for_model": "waiting_for_model",
                "not_indexed": "queued",
            }.get(item.status)  # type: ignore[assignment]
            if mapped is None:  # "stale": searchable in the previous index during a rebuild
                mapped = "queued"
            indexing_counts[mapped] = indexing_counts.get(mapped, 0) + 1
            jobs.append(
                Job(
                    document_id,
                    names.get(document_id, ""),
                    "indexing",
                    mapped,
                    round(item.progress, 1),
                    item.error_code,
                    item.error_message,
                    None,
                )
            )
        order = {"running": 0, "failed": 1, "queued": 2, "waiting_for_model": 3, "cancelled": 4}
        jobs.sort(key=lambda j: (order[j.status], j.stage, j.filename.casefold(), j.document_id))
        return JobsOverview(
            paused=self.control.paused,
            extraction=extraction_counts,
            indexing=indexing_counts,
            indexed_documents=indexed,
            processed_documents=len(indexing),
            jobs=jobs[:MAX_JOBS],
        )

    async def pause(self) -> None:
        await self.control.pause()

    async def resume(self) -> None:
        await self.control.resume()
        self.documents.processor.notify()
        self.knowledge.changed()

    async def retry_failed(self) -> tuple[int, int]:
        """Retry every failed extraction (not cancelled ones) and every failed indexing.
        Returns (extraction jobs, indexing jobs) queued again."""
        failed = [
            d.id
            for d in await asyncio.to_thread(self._unfinished_documents)
            if d.status == "failed" and d.error_code != CANCELLED
        ]
        result = await self.documents.bulk("retry", failed)
        indexing = await self.knowledge.document_indexing()
        failed_indexing = sum(1 for i in indexing.values() if i.status == "failed")
        await self.knowledge.reindex_all(rebuild=False)
        return len(result.succeeded), failed_indexing

    async def cancel_queued(self) -> int:
        """Cancel every document still waiting for extraction."""
        queued = [
            d.id
            for d in await asyncio.to_thread(self._unfinished_documents)
            if d.status == "uploaded"
        ]
        return len((await self.documents.bulk("cancel", queued)).succeeded)

    def _unfinished_documents(self) -> list[Document]:
        repo = self.documents.repository
        found: list[Document] = []
        statuses: tuple[DocumentStatus, ...] = ("processing", "uploaded", "failed")
        for status in statuses:
            items, _ = repo.list_documents(status=status, limit=MAX_JOBS)
            found.extend(items)
        return found

    def _names(self, document_ids: list[str]) -> dict[str, str]:
        return self.documents.repository.names(document_ids)
