import uuid

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from localmind.api.deps import ActivityDep, ChatServiceDep
from localmind.core.activity import ActivityTracker
from localmind.core.errors import AppError
from localmind.modules.chat.schemas import ChatStreamRequest
from localmind.modules.chat.service import ChatService
from localmind.modules.chat.sse import sse_events
from localmind.providers.base import ChatMessage

router = APIRouter(tags=["chat"])


@router.post("/chat/stream")
async def chat_stream(
    request: ChatStreamRequest, service: ChatServiceDep, activity: ActivityDep
) -> StreamingResponse:
    model = service.resolve_model(request.model)
    history = [ChatMessage(role=m.role, content=m.content) for m in request.messages]
    # Background indexing yields while a reply is being generated.
    activity.begin()
    try:
        return await _respond(service, history, model, activity)
    except BaseException:
        activity.end()
        raise


async def _respond(
    service: ChatService, history: list[ChatMessage], model: str, activity: ActivityTracker
) -> StreamingResponse:
    stream = await service.stream(history, model)
    # Pull the first item before responding so runtime/model errors map to HTTP status codes.
    try:
        first = await anext(stream)
    except StopAsyncIteration:
        raise AppError(
            "generation_failed", "The AI runtime returned no response.", status_code=502
        ) from None
    except BaseException:
        await stream.aclose()
        raise
    return StreamingResponse(
        activity.track(sse_events(stream, first, stream_id=str(uuid.uuid4()), model=model)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
