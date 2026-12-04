from dataclasses import dataclass
from datetime import datetime
from typing import Literal

DocumentStatus = Literal["uploaded", "processing", "processed", "failed"]
DOCUMENT_STATUSES: tuple[DocumentStatus, ...] = ("uploaded", "processing", "processed", "failed")


@dataclass(frozen=True, slots=True)
class Document:
    id: str
    original_filename: str
    # Relative to the documents directory; never returned by the API.
    storage_path: str
    mime_type: str
    file_size: int
    checksum: str
    status: DocumentStatus
    created_at: datetime
    updated_at: datetime
    page_count: int | None = None
    chunk_count: int = 0
    error_code: str | None = None
    error_message: str | None = None
    text_preview: str = ""
    chunking_config: str | None = None
    # Increases whenever the document is reset; a job may only save results for its generation.
    generation: int = 0
    processed_at: datetime | None = None
    # Disabled documents stay stored and indexed but are never retrieved (Phase 6).
    enabled: bool = True
    collection_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StoredChunk:
    id: int
    document_id: str
    chunk_index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section_title: str | None
    section_path: tuple[str, ...]
    content_checksum: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class DocumentStats:
    total: int = 0
    uploaded: int = 0
    processing: int = 0
    processed: int = 0
    failed: int = 0
    disabled: int = 0
    # Size of the stored originals.
    total_bytes: int = 0
