"""API schemas for documents. Mirrored in frontend/src/api/types.ts.

Internal details (storage paths, job generations) are never part of a response.
"""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from localmind.modules.documents.models import (
    Document,
    DocumentStats,
    DocumentStatus,
    StoredChunk,
)
from localmind.modules.documents.service import MAX_BULK, BulkResult
from localmind.modules.documents.upload import FILENAME_MAX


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
    # Disabled documents are kept but never used in answers or search.
    enabled: bool
    collection_ids: list[str]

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
            enabled=d.enabled,
            collection_ids=list(d.collection_ids),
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
    disabled: int
    total_bytes: int

    @classmethod
    def from_domain(cls, s: DocumentStats) -> Self:
        return cls(
            total=s.total,
            uploaded=s.uploaded,
            processing=s.processing,
            processed=s.processed,
            failed=s.failed,
            disabled=s.disabled,
            total_bytes=s.total_bytes,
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


DocumentIdField = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
CollectionFilter = Annotated[str, StringConstraints(pattern=r"^([0-9a-f]{32}|none)$")]


class DocumentUpdateSchema(BaseModel):
    """Partial update; omitted fields stay unchanged. Renaming never re-indexes."""

    model_config = ConfigDict(extra="forbid")

    filename: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=FILENAME_MAX)] | None
    ) = None
    enabled: bool | None = None
    collection_ids: Annotated[list[DocumentIdField], Field(max_length=200)] | None = None


class DocumentFilterSchema(BaseModel):
    """The same filters as the document list, for "all matching documents" bulk actions."""

    model_config = ConfigDict(extra="forbid")

    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    status: DocumentStatus | None = None
    enabled: bool | None = None
    collection: CollectionFilter | None = None


BulkAction = Literal[
    "retry",
    "reprocess",
    "cancel",
    "delete",
    "enable",
    "disable",
    "add_to_collection",
    "remove_from_collection",
]


class BulkActionSchema(BaseModel):
    """Either `document_ids` or `filter` selects the documents (at most 1000)."""

    model_config = ConfigDict(extra="forbid")

    action: BulkAction
    document_ids: Annotated[list[DocumentIdField], Field(max_length=MAX_BULK)] | None = None
    filter: DocumentFilterSchema | None = None
    collection_id: DocumentIdField | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.document_ids is None) == (self.filter is None):
            raise ValueError("Give either document_ids or filter.")
        if (
            self.action in ("add_to_collection", "remove_from_collection")
            and not self.collection_id
        ):
            raise ValueError("collection_id is required for this action.")
        return self


class BulkFailureSchema(BaseModel):
    document_id: str
    code: str
    message: str


class BulkResultSchema(BaseModel):
    succeeded: int
    failed: list[BulkFailureSchema]

    @classmethod
    def from_domain(cls, result: BulkResult) -> Self:
        return cls(
            succeeded=len(result.succeeded),
            failed=[
                BulkFailureSchema(document_id=f.document_id, code=f.code, message=f.message)
                for f in result.failed
            ],
        )
