"""Provider-independent embedding interface, separate from text generation (`base.py`).

Business logic depends only on this module and `base.py`. The model is passed per call, so
one provider serves any embedding model the runtime has.
"""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from localmind.providers.base import ProviderHealth, ProviderResponseError


@dataclass(frozen=True, slots=True)
class EmbeddingModelInfo:
    name: str
    installed: bool
    # Content digest of the installed model; changes when the model is updated.
    digest: str | None = None
    size_bytes: int | None = None
    parameter_size: str | None = None


@dataclass(frozen=True, slots=True)
class PullProgress:
    status: str
    completed: int | None = None
    total: int | None = None
    # The layer being downloaded; a model has several, each with its own total.
    digest: str | None = None


class InvalidEmbeddingError(ProviderResponseError):
    """The runtime returned embeddings of the wrong count, shape, dimension or values."""


class EmbeddingProvider(Protocol):
    async def embed(self, text: str, model: str) -> list[float]: ...

    async def embed_batch(self, texts: Sequence[str], model: str) -> list[list[float]]:
        """One vector per text, in order, all of the same dimension.

        Raises `ModelNotFound`, `ProviderUnavailable`, `InvalidEmbeddingError` or another
        `ProviderError`.
        """
        ...

    async def health_check(self) -> ProviderHealth: ...

    async def get_model_info(self, model: str) -> EmbeddingModelInfo: ...

    async def installed_models(self) -> list[str]:
        """Names of every model in the runtime (chat models too), e.g. "qwen3:1.7b"."""
        ...

    def pull_model(self, model: str) -> AsyncIterator[PullProgress]:
        """Download the model, yielding progress until it is installed. Closing the
        iterator stops the download; the runtime keeps finished parts for a later retry."""
        ...

    async def aclose(self) -> None: ...


def validate_embeddings(
    vectors: object, expected_count: int, dimension: int | None = None
) -> list[list[float]]:
    """Check a runtime response: a list of `expected_count` equal-length lists of finite
    numbers, of `dimension` if given."""
    if not isinstance(vectors, list) or len(vectors) != expected_count:
        raise InvalidEmbeddingError(
            f"Expected {expected_count} embeddings, got "
            f"{len(vectors) if isinstance(vectors, list) else type(vectors).__name__}"
        )
    result: list[list[float]] = []
    for vector in vectors:
        if not isinstance(vector, list) or not vector:
            raise InvalidEmbeddingError("An embedding is empty or not a list")
        if not all(isinstance(x, int | float) and not isinstance(x, bool) for x in vector):
            raise InvalidEmbeddingError("An embedding contains non-numeric values")
        values = [float(x) for x in vector]
        if any(x != x or x in (float("inf"), float("-inf")) for x in values):
            raise InvalidEmbeddingError("An embedding contains NaN or infinite values")
        result.append(values)
    dimensions = {len(v) for v in result}
    if len(dimensions) > 1:
        raise InvalidEmbeddingError(f"Embeddings have different dimensions: {sorted(dimensions)}")
    if dimension is not None and result and len(result[0]) != dimension:
        raise InvalidEmbeddingError(
            f"Embedding dimension {len(result[0])} does not match the expected {dimension}"
        )
    return result
