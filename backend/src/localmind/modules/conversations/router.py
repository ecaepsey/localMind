import asyncio
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from localmind.api.deps import ConversationRepositoryDep
from localmind.core.errors import AppError
from localmind.modules.conversations.schemas import (
    CitationSchema,
    ConversationDetailSchema,
    ConversationListSchema,
    ConversationSchema,
    MessageSchema,
    MessageSourcesSchema,
)

router = APIRouter(tags=["conversations"])

Id = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


def _not_found() -> AppError:
    return AppError("conversation_not_found", "The conversation does not exist.", status_code=404)


@router.get("/conversations")
async def list_conversations(
    repo: ConversationRepositoryDep,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ConversationListSchema:
    items, total = await asyncio.to_thread(
        lambda: repo.list_conversations(offset=offset, limit=limit)
    )
    return ConversationListSchema(
        items=[ConversationSchema.from_domain(c) for c in items], total=total
    )


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: Id, repo: ConversationRepositoryDep
) -> ConversationDetailSchema:
    conversation = await asyncio.to_thread(repo.get, conversation_id)
    if conversation is None:
        raise _not_found()
    messages = await asyncio.to_thread(repo.messages, conversation_id)
    return ConversationDetailSchema(
        conversation=ConversationSchema.from_domain(conversation),
        messages=[MessageSchema.from_domain(m) for m in messages],
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: Id, repo: ConversationRepositoryDep) -> Response:
    if not await asyncio.to_thread(repo.delete, conversation_id):
        raise _not_found()
    return Response(status_code=204)


@router.get("/chat/messages/{message_id}/sources")
async def message_sources(message_id: Id, repo: ConversationRepositoryDep) -> MessageSourcesSchema:
    message = await asyncio.to_thread(repo.get_message, message_id)
    if message is None:
        raise AppError("message_not_found", "The message does not exist.", status_code=404)
    return MessageSourcesSchema(
        message_id=message.id,
        sources=[CitationSchema.from_domain(c) for c in message.citations],
    )
