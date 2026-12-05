"""Deterministic embedding provider for tests and offline development.

Vectors are a normalized bag of hashed words, so texts that share words are similar and
results are reproducible. Not semantic: synonyms and translations are not similar.
"""

import asyncio
import hashlib
import math
import re
from collections.abc import AsyncIterator, Sequence

from localmind.providers.base import ModelNotFound, ProviderHealth, ProviderUnavailable
from localmind.providers.embeddings import EmbeddingModelInfo, PullProgress

_WORD = re.compile(r"\w+")


def fake_vector(text: str, dimension: int) -> list[float]:
    vector = [0.0] * dimension
    for word in _WORD.findall(text.casefold()):
        digest = hashlib.sha256(word.encode()).digest()
        index = int.from_bytes(digest[:4], "little") % dimension
        vector[index] += 1.0 if digest[4] % 2 else -1.0
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0:
        vector[0] = 1.0
        return vector
    return [x / norm for x in vector]


class FakeEmbeddingProvider:
    def __init__(
        self,
        *,
        dimension: int = 32,
        installed: Sequence[str] = ("fake-embed",),
        available: bool = True,
        delay: float = 0.0,
    ) -> None:
        self.dimension = dimension
        self.installed = set(installed)
        self.available = available
        self.delay = delay
        self.digests = {name: f"sha256:{name}" for name in installed}
        self.calls: list[list[str]] = []
        self.fail_next: Exception | None = None

    async def embed(self, text: str, model: str) -> list[float]:
        return (await self.embed_batch([text], model))[0]

    async def embed_batch(self, texts: Sequence[str], model: str) -> list[list[float]]:
        self._check(model)
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        self.calls.append(list(texts))
        if self.delay:
            await asyncio.sleep(self.delay)
        return [fake_vector(text, self.dimension) for text in texts]

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(available=self.available, version="fake")

    async def installed_models(self) -> list[str]:
        if not self.available:
            raise ProviderUnavailable("fake runtime is down")
        return sorted(self.installed)

    async def get_model_info(self, model: str) -> EmbeddingModelInfo:
        if not self.available:
            raise ProviderUnavailable("fake runtime is down")
        if model not in self.installed:
            return EmbeddingModelInfo(name=model, installed=False)
        return EmbeddingModelInfo(
            name=model, installed=True, digest=self.digests[model], size_bytes=1000
        )

    async def pull_model(self, model: str) -> AsyncIterator[PullProgress]:
        if not self.available:
            raise ProviderUnavailable("fake runtime is down")
        for completed in (0, 500, 1000):
            if self.delay:
                await asyncio.sleep(self.delay)
            yield PullProgress("pulling", completed, 1000, "sha256:layer")
        self.installed.add(model)
        self.digests[model] = f"sha256:{model}"
        yield PullProgress("success")

    async def aclose(self) -> None:
        return None

    def _check(self, model: str) -> None:
        if not self.available:
            raise ProviderUnavailable("fake runtime is down")
        if model not in self.installed:
            raise ModelNotFound(model)
