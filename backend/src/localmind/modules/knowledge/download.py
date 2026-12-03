"""Embedding model download through the AI runtime, started from the browser.

One download at a time. Progress is kept in memory (it only matters while the page is
open); Ollama keeps finished parts on disk, so a failed or interrupted download resumes where
it stopped when retried.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from localmind.providers.base import ModelNotFound, ProviderError, ProviderUnavailable
from localmind.providers.embeddings import EmbeddingProvider

logger = logging.getLogger(__name__)

DownloadStatus = Literal["idle", "downloading", "completed", "failed"]


@dataclass
class DownloadState:
    status: DownloadStatus = "idle"
    model: str | None = None
    completed_bytes: int = 0
    total_bytes: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    _layers: dict[str, tuple[int, int]] = field(default_factory=dict, repr=False)

    @property
    def fraction(self) -> float | None:
        if not self.total_bytes:
            return None
        return min(1.0, self.completed_bytes / self.total_bytes)


class ModelDownloader:
    def __init__(self, provider: EmbeddingProvider, on_complete: Callable[[], None]) -> None:
        self.provider = provider
        self.on_complete = on_complete
        self.state = DownloadState()
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self, model: str) -> bool:
        """Start downloading `model`; False if a download is already running."""
        if self.running:
            return False
        self.state = DownloadState(status="downloading", model=model)
        self._task = asyncio.create_task(self._download(model), name="model-download")
        return True

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _download(self, model: str) -> None:
        state = self.state
        logger.info("Downloading embedding model %s", model)
        try:
            async for progress in self.provider.pull_model(model):
                if progress.digest and progress.total:
                    state._layers[progress.digest] = (progress.completed or 0, progress.total)
                    state.completed_bytes = sum(done for done, _ in state._layers.values())
                    state.total_bytes = sum(total for _, total in state._layers.values())
        except ModelNotFound:
            self._fail("model_not_available", f"The model '{model}' does not exist in the library.")
            return
        except ProviderUnavailable:
            self._fail("ai_runtime_unavailable", "The AI runtime is not reachable.")
            return
        except ProviderError as exc:
            self._fail("download_failed", str(exc))
            return
        state.status = "completed"
        if state.total_bytes:
            state.completed_bytes = state.total_bytes
        logger.info("Embedding model %s downloaded", model)
        self.on_complete()

    def _fail(self, code: str, message: str) -> None:
        logger.warning("Embedding model download failed: %s", code)
        self.state.status = "failed"
        self.state.error_code = code
        self.state.error_message = message
