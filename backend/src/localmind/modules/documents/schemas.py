"""API schemas for documents. Mirrored in frontend/src/api/types.ts.

Internal details (storage paths, job generations) are never part of a response.
"""

from datetime import datetime
from typing import Self

from pydantic import BaseModel

from localmind.modules.documents.models import (
    Document,
    DocumentStats,
    DocumentStatus,
    StoredChunk,
)


class DocumentSchema(BaseModel):
    id: str
    filename: str
    mime_type: str
    file_size: int
    checksum: str
    status: DocumentStatus
    page_count: int | None
    chunk_count: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None

    @classmethod
    def from_domain(cls, d: Document) -> Self:
        return cls(
            id=d.id,
            filename=d.original_filename,
            mime_type=d.mime_type,
            file_size=d.file_size,
            checksum=d.checksum,
            status=d.status,
            page_count=d.page_count,
            chunk_count=d.chunk_count,
            error_code=d.error_code,
            error_message=d.error_message,
            created_at=d.created_at,
            updated_at=d.updated_at,
            processed_at=d.processed_at,
        )


class DocumentDetailSchema(DocumentSchema):
    # The start of the extracted text (empty until processed).
    text_preview: str

    @classmethod
    def from_domain(cls, d: Document) -> Self:
        return cls.model_validate(
            {**DocumentSchema.from_domain(d).model_dump(), "text_preview": d.text_preview}
        )


class DocumentStatsSchema(BaseModel):
    total: int
    uploaded: int
    processing: int
    processed: int
    failed: int

    @classmethod
    def from_domain(cls, s: DocumentStats) -> Self:
        return cls(
            total=s.total,
            uploaded=s.uploaded,
            processing=s.processing,
            processed=s.processed,
            failed=s.failed,
        )


class DocumentListSchema(BaseModel):
    items: list[DocumentSchema]
    total: int
    offset: int
    limit: int
    # Counts across all documents, regardless of search and pagination.
    stats: DocumentStatsSchema
    # Upload limit, so the browser can reject large files before sending them.
    max_upload_bytes: int


class DocumentStatusSchema(BaseModel):
    id: str
    status: DocumentStatus
    chunk_count: int
    error_code: str | None
    error_message: str | None
    updated_at: datetime

    @classmethod
    def from_domain(cls, d: Document) -> Self:
        return cls(
            id=d.id,
            status=d.status,
            chunk_count=d.chunk_count,
            error_code=d.error_code,
            error_message=d.error_message,
            updated_at=d.updated_at,
        )


class ChunkSchema(BaseModel):
    id: int
    index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section_title: str | None
    section_path: list[str]
    content_checksum: str

    @classmethod
    def from_domain(cls, c: StoredChunk) -> Self:
        return cls(
            id=c.id,
            index=c.chunk_index,
            content=c.content,
            token_count=c.token_count,
            page_start=c.page_start,
            page_end=c.page_end,
            section_title=c.section_title,
            section_path=list(c.section_path),
            content_checksum=c.content_checksum,
        )


class ChunkListSchema(BaseModel):
    items: list[ChunkSchema]
    total: int
    offset: int
    limit: int
