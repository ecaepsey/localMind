"""EmbeddingProvider for the Ollama HTTP API (`/api/embed`, `/api/tags`, `/api/pull`)."""

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from localmind.providers.base import (
    ModelNotFound,
    ProviderHealth,
    ProviderResponseError,
    ProviderUnavailable,
)
from localmind.providers.embeddings import EmbeddingModelInfo, PullProgress, validate_embeddings


def full_model_name(model: str) -> str:
    """Ollama's canonical name: `bge-m3` is listed as `bge-m3:latest`."""
    return model if ":" in model.rsplit("/", 1)[-1] else f"{model}:latest"


class OllamaEmbeddingProvider:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 120.0,
        keep_alive: str = "1m",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._keep_alive = keep_alive
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds, connect=5.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed(self, text: str, model: str) -> list[float]:
        return (await self.embed_batch([text], model))[0]

    async def embed_batch(self, texts: Sequence[str], model: str) -> list[list[float]]:
        if not texts:
            return []
        payload = {
            "model": model,
            "input": list(texts),
            # Inputs longer than the model's context are cut rather than rejected; LocalMind's
            # chunks are far below the 8192-token limit of current embedding models.
            "truncate": True,
            "keep_alive": self._keep_alive,
        }
        data = await self._request("POST", "/api/embed", model=model, json=payload)
        return validate_embeddings(data.get("embeddings"), len(texts))

    async def health_check(self) -> ProviderHealth:
        try:
            data = await self._request("GET", "/api/version")
        except ProviderUnavailable:
            return ProviderHealth(available=False, detail="AI runtime is not reachable")
        except ProviderResponseError as exc:
            return ProviderHealth(available=False, detail=str(exc))
        return ProviderHealth(available=True, version=data.get("version"))

    async def installed_models(self) -> list[str]:
        data = await self._request("GET", "/api/tags")
        return [str(item.get("name", "")) for item in data.get("models", []) if item.get("name")]

    async def get_model_info(self, model: str) -> EmbeddingModelInfo:
        data = await self._request("GET", "/api/tags")
        wanted = full_model_name(model)
        for item in data.get("models", []):
            if full_model_name(str(item.get("name", ""))) == wanted:
                details = item.get("details") or {}
                return EmbeddingModelInfo(
                    name=model,
                    installed=True,
                    digest=item.get("digest"),
                    size_bytes=item.get("size"),
                    parameter_size=details.get("parameter_size"),
                )
        return EmbeddingModelInfo(name=model, installed=False)

    async def pull_model(self, model: str) -> AsyncIterator[PullProgress]:
        try:
            # No read timeout: a large layer can take a while between progress lines on a
            # slow connection.
            async with self._client.stream(
                "POST",
                "/api/pull",
                json={"model": model, "stream": True},
                timeout=httpx.Timeout(None, connect=5.0),
            ) as response:
                if response.status_code != httpx.codes.OK:
                    await response.aread()
                    raise _error_from_response(response, model)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    data = _parse_json(line)
                    if "error" in data:
                        message = str(data["error"])
                        if "not found" in message or "does not exist" in message:
                            raise ModelNotFound(model)
                        raise ProviderResponseError(f"Download failed: {message[:200]}")
                    progress = PullProgress(
                        status=str(data.get("status", "")),
                        completed=data.get("completed"),
                        total=data.get("total"),
                        digest=data.get("digest"),
                    )
                    yield progress
                    if progress.status == "success":
                        return
                raise ProviderResponseError("The download ended before completion")
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ProviderUnavailable(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError(f"{type(exc).__name__}: {exc}") from exc

    async def _request(
        self, method: str, path: str, *, model: str | None = None, json: Any = None
    ) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path, json=json)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise ProviderUnavailable(str(exc)) from exc
        except httpx.TimeoutException as exc:
            raise ProviderResponseError("The AI runtime did not respond in time") from exc
        except httpx.HTTPError as exc:
            raise ProviderResponseError(f"{type(exc).__name__}: {exc}") from exc
        if response.status_code != httpx.codes.OK:
            raise _error_from_response(response, model)
        return _parse_json(response.text)


def _parse_json(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderResponseError("Malformed JSON from Ollama") from exc
    if not isinstance(data, dict):
        raise ProviderResponseError("Unexpected response shape from Ollama")
    return data


def _error_from_response(
    response: httpx.Response, model: str | None
) -> ProviderResponseError | ModelNotFound:
    try:
        message = str(response.json().get("error", ""))
    except (json.JSONDecodeError, AttributeError):
        message = response.text
    if response.status_code == httpx.codes.NOT_FOUND and model is not None:
        return ModelNotFound(model)
    # Ollama answers 400 "... does not support embeddings" for chat-only models.
    return ProviderResponseError(f"Ollama HTTP {response.status_code}: {message[:200]}")
