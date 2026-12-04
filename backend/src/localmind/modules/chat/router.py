from collections.abc import AsyncGenerator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from localmind.api.deps import ActivityDep, RAGServiceDep
from localmind.modules.chat.schemas import ChatTurnRequest
from localmind.modules.chat.sse import encode_event
from localmind.modules.rag.service import RAGEvent

router = APIRouter(tags=["chat"])


@router.post("/chat/stream")
async def chat_stream(
    request: ChatTurnRequest, rag: RAGServiceDep, activity: ActivityDep
) -> StreamingResponse:
    """Answer one message as server-sent events: `start`, `retrieval`, `sources`,
    `thinking`/`token`, optionally `retry`, then `done` or `error`."""
    # Background indexing yields while a reply is being generated.
    activity.begin()
    try:
        turn = await rag.prepare(
            conversation_id=request.conversation_id,
            client_message_id=request.client_message_id,
            message=request.message,
            model=request.model,
            assistant_id=request.assistant_id,
        )
    except BaseException:
        activity.end()
        raise
    return StreamingResponse(
        activity.track(_encode(rag.stream(turn))),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _encode(events: AsyncGenerator[RAGEvent, None]) -> AsyncGenerator[bytes, None]:
    try:
        async for event in events:
            yield encode_event(event.name, event.data)
    finally:
        # Closing propagates to the model stream, which stops generation.
        await events.aclose()
