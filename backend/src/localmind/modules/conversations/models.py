from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

MessageRole = Literal["user", "assistant"]
MessageStatus = Literal["streaming", "complete", "stopped", "failed", "interrupted"]
# available: the cited text is still in the document; changed: the document was reprocessed
# and that text is gone (the stored excerpt is the earlier version); deleted: the document
# was deleted and its excerpt erased.
SourceAvailability = Literal["available", "changed", "deleted"]


@dataclass(frozen=True, slots=True)
class Conversation:
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    # None: the default assistant (also after the conversation's assistant was deleted).
    assistant_id: int | None = None


@dataclass(frozen=True, slots=True)
class Citation:
    """A source given to the model, with metadata from the database at answer time."""

    source_id: str  # "S1", assigned by LocalMind for one answer
    position: int
    cited: bool
    document_id: str | None
    chunk_id: int | None
    document_name: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    section_path: tuple[str, ...]
    excerpt: str | None
    content_checksum: str | None
    document_deleted: bool = False
    availability: SourceAvailability = "available"


@dataclass(frozen=True, slots=True)
class ChatMessageRecord:
    id: str
    conversation_id: str
    role: MessageRole
    content: str
    status: MessageStatus
    created_at: datetime
    client_message_id: str | None = None
    reply_to: str | None = None
    model: str | None = None
    knowledge_mode: str | None = None
    retrieval_status: str | None = None
    validation_status: str | None = None
    finish_reason: str | None = None
    error_code: str | None = None
    diagnostics: dict[str, object] | None = None
    completed_at: datetime | None = None
    citations: tuple[Citation, ...] = field(default=())
