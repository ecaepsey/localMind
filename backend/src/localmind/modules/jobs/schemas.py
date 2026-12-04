"""API schemas for processing jobs. Mirrored in frontend/src/api/types.ts."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel

from localmind.modules.jobs.service import Job, JobsOverview, JobStage, JobStatus


class JobSchema(BaseModel):
    document_id: str
    filename: str
    stage: JobStage
    status: JobStatus
    # Indexing progress in percent; None for extraction (a document is processed in one go).
    progress: float | None
    error_code: str | None
    error_message: str | None
    updated_at: datetime | None

    @classmethod
    def from_domain(cls, j: Job) -> Self:
        return cls(
            document_id=j.document_id,
            filename=j.filename,
            stage=j.stage,
            status=j.status,
            progress=j.progress,
            error_code=j.error_code,
            error_message=j.error_message,
            updated_at=j.updated_at,
        )


class JobCountsSchema(BaseModel):
    queued: int = 0
    running: int = 0
    failed: int = 0
    cancelled: int = 0
    waiting_for_model: int = 0


class JobsOverviewSchema(BaseModel):
    paused: bool
    extraction: JobCountsSchema
    indexing: JobCountsSchema
    indexed_documents: int
    processed_documents: int
    jobs: list[JobSchema]

    @classmethod
    def from_domain(cls, o: JobsOverview) -> Self:
        return cls(
            paused=o.paused,
            extraction=JobCountsSchema(**o.extraction),
            indexing=JobCountsSchema(**o.indexing),
            indexed_documents=o.indexed_documents,
            processed_documents=o.processed_documents,
            jobs=[JobSchema.from_domain(j) for j in o.jobs],
        )


class RetryResultSchema(BaseModel):
    extraction: int
    indexing: int


class CancelResultSchema(BaseModel):
    cancelled: int
