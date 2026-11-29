"""Server-Sent Events encoding of a provider chat stream.

Event sequence: `start`, zero or more `thinking` and `token` events, then exactly one of
`done` or `error`. `thinking` carries reasoning output and `token` the answer text; both have
a `content` field. Thinking models usually send all `thinking` events before the first `token`.
"""

import json
import logging
import time
from collections.abc import AsyncGenerator

from localmind.core.errors import provider_error_to_app_error
from localmind.providers.base import ChatChunk, ChatResult, ChatStream, ProviderError

logger = logging.getLogger(__name__)


def encode_event(event: str, data: dict[str, object]) -> bytes:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n".encode()


async def sse_events(
    stream: ChatStream,
    first: ChatChunk | ChatResult,
    *,
    stream_id: str,
    model: str,
) -> AsyncGenerator[bytes, None]:
    """Encode `stream` as SSE. `first` is the item already pulled to surface early errors.

    Closing this generator (client disconnect) closes `stream`, which cancels generation.
    """
    started = time.monotonic()
    yield encode_event("start", {"id": stream_id, "model": model})
    try:
        item: ChatChunk | ChatResult = first
        while True:
            if isinstance(item, ChatResult):
                yield encode_event(
                    "done",
                    {
                        "finish_reason": item.finish_reason,
                        "usage": {
                            "prompt_tokens": item.prompt_tokens,
                            "completion_tokens": item.completion_tokens,
                        },
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    },
                )
                return
            if item.thinking:
                yield encode_event("thinking", {"content": item.thinking})
            if item.content:
                yield encode_event("token", {"content": item.content})
            try:
                item = await anext(stream)
            except StopAsyncIteration:
                logger.warning("Chat stream %s ended without a final result", stream_id)
                yield encode_event(
                    "error",
                    {
                        "code": "generation_failed",
                        "message": "The response ended unexpectedly.",
                        "retryable": True,
                    },
                )
                return
    except ProviderError as exc:
        logger.warning("Chat stream %s failed: %s", stream_id, type(exc).__name__)
        err = provider_error_to_app_error(exc)
        yield encode_event(
            "error", {"code": err.code, "message": err.message, "retryable": err.retryable}
        )
    finally:
        await stream.aclose()
