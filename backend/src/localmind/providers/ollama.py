"""AIProvider implementation for the Ollama HTTP API (https://github.com/ollama/ollama/blob/main/docs/api.md)."""

import json
from collections.abc import Sequence
from typing import Any

import httpx

from localmind.providers.base import (
    ChatChunk,
    ChatMessage,
    ChatResult,
    ChatStream,
    FinishReason,
    GenerationOptions,
    ModelInfo,
    ModelNotFound,
    ProviderHealth,
    ProviderResponseError,
    ProviderUnavailable,
)


class OllamaProvider:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds, connect=5.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def chat(
        self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions
    ) -> ChatResult:
        payload = _chat_payload(messages, model, options, stream=False)
        data = await self._request_json("POST", "/api/chat", model=model, json=payload)
        message = data.get("message", {})
        return _result_from(data, message.get("content", ""), message.get("thinking", ""))

    async def stream_chat(
        self, messages: Sequence[ChatMessage], model: str, options: GenerationOptions
    ) -> ChatStream:
        payload = _chat_payload(messages, model, options, stream=True)
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as response:
                if response.status_code != httpx.codes.OK:
                    await response.aread()
                    raise _error_from_response(response, model)
                parts: list[str] = []
                thinking_parts: list[str] = []
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = _parse_json(line)
                    if "error" in data:
                        raise ProviderResponseError(str(data["error"]))
                    message = data.get("message", {})
                    content = message.get("content", "")
                    thinking = message.get("thinking", "")
                    if content or thinking:
                        parts.append(content)
                        thinking_parts.append(thinking)
                        yield ChatChunk(content, thinking)
                    if data.get("done"):
                        yield _result_from(data, "".join(parts), "".join(thinking_parts))
                        return
                raise ProviderResponseError("Ollama stream ended before completion")
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ProviderUnavailable(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError(f"{type(exc).__name__}: {exc}") from exc

    async def list_models(self) -> list[ModelInfo]:
        data = await self._request_json("GET", "/api/tags")
        models = []
        for item in data.get("models", []):
            details = item.get("details") or {}
            models.append(
                ModelInfo(
                    id=item["name"],
                    size_bytes=item.get("size"),
                    family=details.get("family"),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                )
            )
        return models

    async def health_check(self) -> ProviderHealth:
        try:
            data = await self._request_json("GET", "/api/version")
        except ProviderUnavailable:
            return ProviderHealth(available=False, detail="AI runtime is not reachable")
        except ProviderResponseError as exc:
            return ProviderHealth(available=False, detail=str(exc))
        return ProviderHealth(available=True, version=data.get("version"))

    async def _request_json(
        self, method: str, path: str, *, model: str | None = None, json: Any = None
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path, json=json)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ProviderUnavailable(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code != httpx.codes.OK:
            raise _error_from_response(response, model)
        return _parse_json(response.text)


def _chat_payload(
    messages: Sequence[ChatMessage], model: str, options: GenerationOptions, *, stream: bool
) -> dict[str, Any]:
    runtime_options: dict[str, Any] = {}
    if options.temperature is not None:
        runtime_options["temperature"] = options.temperature
    if options.num_ctx is not None:
        runtime_options["num_ctx"] = options.num_ctx
    if options.max_tokens is not None:
        runtime_options["num_predict"] = options.max_tokens
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": m.role, "content": m.content} for m in messages],
        "stream": stream,
        "options": runtime_options,
    }
    if options.think is not None:
        payload["think"] = options.think
    return payload


def _parse_json(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderResponseError("Malformed JSON from Ollama") from exc
    if not isinstance(data, dict):
        raise ProviderResponseError("Unexpected response shape from Ollama")
    return data


def _result_from(data: dict[str, Any], content: str, thinking: str) -> ChatResult:
    finish_reason: FinishReason = "length" if data.get("done_reason") == "length" else "stop"
    return ChatResult(
        content=content,
        finish_reason=finish_reason,
        prompt_tokens=data.get("prompt_eval_count"),
        completion_tokens=data.get("eval_count"),
        thinking=thinking,
    )


def _error_from_response(
    response: httpx.Response, model: str | None
) -> ProviderResponseError | ModelNotFound:
    try:
        message = str(response.json().get("error", ""))
    except (json.JSONDecodeError, AttributeError):
        message = response.text
    if response.status_code == httpx.codes.NOT_FOUND and model is not None:
        return ModelNotFound(model)
    return ProviderResponseError(f"Ollama HTTP {response.status_code}: {message[:200]}")
