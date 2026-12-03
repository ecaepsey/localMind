from dataclasses import dataclass
from datetime import datetime
from typing import Literal

IndexStatus = Literal["building", "active", "retired"]


@dataclass(frozen=True, slots=True)
class EmbeddingIndex:
    """Vectors of one embedding model version. Vectors from different indexes are never
    compared."""

    id: int
    model_name: str
    model_digest: str
    dimension: int
    status: IndexStatus
    created_at: datetime
    activated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DocumentProgress:
    document_id: str
    total_chunks: int
    indexed_chunks: int


@dataclass(frozen=True, slots=True)
class IndexingFailure:
    document_id: str
    index_id: int
    error_code: str
    error_message: str
    attempts: int


@dataclass(frozen=True, slots=True)
class PendingChunk:
    """Text that still needs an embedding in an index (one per distinct checksum)."""

    content_checksum: str
    content: str
