import json
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from localmind.providers.base import (
    ChatChunk,
    ChatMessage,
    ChatResult,
    GenerationOptions,
    ModelNotFound,
    ProviderResponseError,
    ProviderUnavailable,
)
from localmind.providers.ollama import OllamaProvider

MESSAGES = [ChatMessage(role="user", content="Hi")]
OPTIONS = GenerationOptions(num_ctx=2048, max_tokens=128, think=False)


def ndjson(*objects: dict[str, object]) -> bytes:
    return b"".join(json.dumps(o).encode() + b"\n" for o in objects)


def chunk(content: str) -> dict[str, object]:
    return {"message": {"role": "assistant", "content": content}, "done": False}


def thinking_chunk(thinking: str) -> dict[str, object]:
    return {"message": {"role": "assistant", "content": "", "thinking": thinking}, "done": False}


DONE = {
    "message": {"role": "assistant", "content": ""},
    "done": True,
    "done_reason": "stop",
    "prompt_eval_count": 12,
    "eval_count": 3,
}


def provider_for(handler: Callable[[httpx.Request], httpx.Response]) -> OllamaProvider:
    return OllamaProvider("http://ollama.test", transport=httpx.MockTransport(handler))


async def collect(provider: OllamaProvider) -> list[ChatChunk | ChatResult]:
    return [item async for item in provider.stream_chat(MESSAGES, "qwen3:1.7b", OPTIONS)]


async def test_stream_chat_parses_ndjson_and_sends_options() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=ndjson(chunk("Hel"), chunk("lo"), DONE))

    items = await collect(provider_for(handler))

    assert items == [
        ChatChunk("Hel"),
        ChatChunk("lo"),
        ChatResult("Hello", "stop", prompt_tokens=12, completion_tokens=3),
    ]
    assert seen == {
        "model": "qwen3:1.7b",
        "messages": [{"role": "user", "content": "Hi"}],
        "stream": True,
        "think": False,
        "options": {"num_ctx": 2048, "num_predict": 128},
    }


async def test_stream_chat_keeps_thinking_separate_from_content() -> None:
    body = ndjson(thinking_chunk("Let me "), thinking_chunk("think."), chunk("Hi"), DONE)
    items = await collect(provider_for(lambda _: httpx.Response(200, content=body)))

    assert items == [
        ChatChunk("", "Let me "),
        ChatChunk("", "think."),
        ChatChunk("Hi"),
        ChatResult("Hi", "stop", prompt_tokens=12, completion_tokens=3, thinking="Let me think."),
    ]


async def test_omits_think_when_unset() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=ndjson(DONE))

    provider = provider_for(handler)
    _ = [i async for i in provider.stream_chat(MESSAGES, "m", GenerationOptions())]
    assert "think" not in seen
    assert seen["options"] == {}


async def test_length_finish_reason() -> None:
    done = {**DONE, "done_reason": "length"}
    items = await collect(provider_for(lambda _: httpx.Response(200, content=ndjson(done))))
    assert isinstance(items[-1], ChatResult)
    assert items[-1].finish_reason == "length"


async def test_connection_refused_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    provider = provider_for(handler)
    with pytest.raises(ProviderUnavailable):
        await collect(provider)
    with pytest.raises(ProviderUnavailable):
        await provider.list_models()
    assert (await provider.health_check()).available is False


async def test_unknown_model_is_model_not_found() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'qwen3:1.7b' not found"})

    with pytest.raises(ModelNotFound) as exc_info:
        await collect(provider_for(handler))
    assert exc_info.value.model == "qwen3:1.7b"


async def test_server_error_is_response_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "out of memory"})

    with pytest.raises(ProviderResponseError, match="out of memory"):
        await collect(provider_for(handler))


async def test_mid_stream_error_line() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=ndjson(chunk("a"), {"error": "runner crashed"}))

    provider = provider_for(handler)
    stream = provider.stream_chat(MESSAGES, "m", OPTIONS)
    assert await anext(stream) == ChatChunk("a")
    with pytest.raises(ProviderResponseError, match="runner crashed"):
        await anext(stream)


async def test_truncated_stream_is_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=ndjson(chunk("a")))

    with pytest.raises(ProviderResponseError, match="ended before completion"):
        await collect(provider_for(handler))


async def test_malformed_line_is_error() -> None:
    with pytest.raises(ProviderResponseError, match="Malformed"):
        await collect(provider_for(lambda _: httpx.Response(200, content=b"not json\n")))


class TrackingStream(httpx.AsyncByteStream):
    def __init__(self, lines: list[bytes]) -> None:
        self.lines = lines
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for line in self.lines:
            yield line

    async def aclose(self) -> None:
        self.closed = True


async def test_closing_stream_closes_http_response() -> None:
    body = TrackingStream([ndjson(chunk("a")), ndjson(chunk("b")), ndjson(DONE)])
    provider = provider_for(lambda _: httpx.Response(200, stream=body))
    stream = provider.stream_chat(MESSAGES, "m", OPTIONS)
    assert await anext(stream) == ChatChunk("a")
    await stream.aclose()
    assert body.closed


async def test_list_models_and_health() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.12.0"})
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "qwen3:1.7b",
                        "size": 1_400_000_000,
                        "details": {
                            "family": "qwen3",
                            "parameter_size": "2.0B",
                            "quantization_level": "Q4_K_M",
                        },
                    }
                ]
            },
        )

    provider = provider_for(handler)
    models = await provider.list_models()
    assert models[0].id == "qwen3:1.7b"
    assert models[0].quantization == "Q4_K_M"
    health = await provider.health_check()
    assert health.available is True
    assert health.version == "0.12.0"


async def test_non_streaming_chat() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**DONE, "message": {"content": "Hi there"}})

    result = await provider_for(handler).chat(MESSAGES, "m", OPTIONS)
    assert result == ChatResult("Hi there", "stop", prompt_tokens=12, completion_tokens=3)


async def test_non_streaming_chat_keeps_thinking() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        message = {"content": "51", "thinking": "17*3 is 51."}
        return httpx.Response(200, json={**DONE, "message": message})

    result = await provider_for(handler).chat(MESSAGES, "m", OPTIONS)
    assert result.content == "51"
    assert result.thinking == "17*3 is 51."
