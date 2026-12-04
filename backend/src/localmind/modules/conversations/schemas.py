"""API schemas for conversations and message sources. Mirrored in frontend/src/api/types.ts."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel

from localmind.modules.conversations.models import (
    ChatMessageRecord,
    Citation,
    Conversation,
    MessageRole,
    MessageStatus,
    SourceAvailability,
)


class ConversationSchema(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    # None: the default assistant.
    assistant_id: int | None

    @classmethod
    def from_domain(cls, c: Conversation) -> Self:
        return cls(
            id=c.id,
            title=c.title,
            created_at=c.created_at,
            updated_at=c.updated_at,
            assistant_id=c.assistant_id,
        )


class ConversationListSchema(BaseModel):
    items: list[ConversationSchema]
    total: int


class CitationSchema(BaseModel):
    source_id: str
    # 1-based number shown to users ("[1]").
    number: int
    cited: bool
    availability: SourceAvailability
    document_id: str | None
    chunk_id: int | None
    document_name: str
    page_start: int | None
    page_end: int | None
    section_title: str | None
    section_path: list[str]
    excerpt: str | None

    @classmethod
    def from_domain(cls, c: Citation) -> Self:
        return cls(
            source_id=c.source_id,
            number=c.position,
            cited=c.cited,
            availability=c.availability,
            document_id=c.document_id,
            chunk_id=c.chunk_id,
            document_name=c.document_name,
            page_start=c.page_start,
            page_end=c.page_end,
            section_title=c.section_title,
            section_path=list(c.section_path),
            excerpt=c.excerpt,
        )


class MessageSchema(BaseModel):
    id: str
    role: MessageRole
    content: str
    status: MessageStatus
    created_at: datetime
    completed_at: datetime | None
    client_message_id: str | None
    model: str | None
    knowledge_mode: str | None
    retrieval_status: str | None
    validation_status: str | None
    finish_reason: str | None
    error_code: str | None
    diagnostics: dict[str, object] | None
    citations: list[CitationSchema]

    @classmethod
    def from_domain(cls, m: ChatMessageRecord) -> Self:
        return cls(
            id=m.id,
            role=m.role,
            content=m.content,
            status=m.status,
            created_at=m.created_at,
            completed_at=m.completed_at,
            client_message_id=m.client_message_id,
            model=m.model,
            knowledge_mode=m.knowledge_mode,
            retrieval_status=m.retrieval_status,
            validation_status=m.validation_status,
            finish_reason=m.finish_reason,
            error_code=m.error_code,
            diagnostics=m.diagnostics,
            citations=[CitationSchema.from_domain(c) for c in m.citations],
        )


class ConversationDetailSchema(BaseModel):
    conversation: ConversationSchema
    messages: list[MessageSchema]


class MessageSourcesSchema(BaseModel):
    message_id: str
    sources: list[CitationSchema]
