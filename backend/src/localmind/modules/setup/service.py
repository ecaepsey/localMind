"""First-launch setup (Phase 7): hardware check, model choice, and getting the AI runtime and
models ready (download with progress, cancel and retry), then the existing profile,
assistant and document screens. Progress is saved after every step.

Downloads resume: Ollama keeps finished parts of a model, and the runtime download continues
from its partial file, so "Retry" after a cancel, a failure or a restart picks up where it
stopped.
"""

import asyncio
import logging
from dataclasses import dataclass

from localmind.core.config import Settings
from localmind.core.errors import AppError
from localmind.db import Database
from localmind.modules.knowledge.download import DownloadState, ModelDownloader
from localmind.modules.knowledge.service import KnowledgeService
from localmind.modules.setup.hardware import Hardware, detect
from localmind.modules.setup.recommend import CATALOG, Recommendation, recommend
from localmind.modules.setup.state import (
    SetupRepository,
    SetupState,
    SetupStep,
    apply_setup_choices,
)
from localmind.providers.base import ProviderError
from localmind.providers.embeddings import EmbeddingProvider
from localmind.providers.runtime import AIRuntime, RuntimeStatus

logger = logging.getLogger(__name__)

__all__ = ["SetupService", "apply_setup_choices"]

# How long preparation waits for the runtime to answer after installing or starting it.
_RUNTIME_WAIT_SECONDS = 120.0


@dataclass(frozen=True, slots=True)
class ModelReadiness:
    name: str
    installed: bool
    download: DownloadState


@dataclass(frozen=True, slots=True)
class SetupStatus:
    state: SetupState
    hardware: Hardware
    recommendation: Recommendation
    runtime: RuntimeStatus
    runtime_reachable: bool
    chat_model: ModelReadiness
    embedding_model: ModelReadiness
    preparing: bool
    error_code: str | None
    error_message: str | None

    @property
    def ready(self) -> bool:
        return (
            self.runtime_reachable and self.chat_model.installed and self.embedding_model.installed
        )


class SetupService:
    def __init__(
        self,
        db: Database,
        runtime: AIRuntime,
        provider: EmbeddingProvider,
        knowledge: KnowledgeService,
        settings: Settings,
    ) -> None:
        self.repository = SetupRepository(db)
        self.runtime = runtime
        self.provider = provider
        self.knowledge = knowledge
        self.settings = settings
        self.chat_downloader = ModelDownloader(provider, on_complete=lambda: None)
        self._hardware: Hardware | None = None
        self._task: asyncio.Task[None] | None = None
        self._error: tuple[str, str] | None = None

    @property
    def preparing(self) -> bool:
        return self._task is not None and not self._task.done()

    async def status(self, *, refresh_hardware: bool = False) -> SetupStatus:
        if self._hardware is None or refresh_hardware:
            self._hardware = await asyncio.to_thread(detect, self.settings.resolved_data_dir())
        state = await asyncio.to_thread(self.repository.get)
        installed, reachable = await self._installed()
        runtime = self.runtime.status()
        recommendation = recommend(
            self._hardware,
            installed,
            runtime_installed=runtime.state not in ("not_installed", "unsupported", "downloading"),
        )
        chat = state.chat_model or recommendation.chat_model
        embedding = self.knowledge.indexer.model
        names = {_full(n) for n in installed}
        return SetupStatus(
            state=state,
            hardware=self._hardware,
            recommendation=recommendation,
            runtime=runtime,
            runtime_reachable=reachable,
            chat_model=ModelReadiness(chat, _full(chat) in names, self.chat_downloader.state),
            embedding_model=ModelReadiness(
                embedding, _full(embedding) in names, self.knowledge.downloader.state
            ),
            preparing=self.preparing,
            error_code=self._error[0] if self._error else None,
            error_message=self._error[1] if self._error else None,
        )

    def choose_model(self, model: str, installed: list[str]) -> SetupState:
        allowed = {m.name for m in CATALOG} | {n.removesuffix(":latest") for n in installed}
        if model not in allowed:
            raise AppError("model_not_offered", "This model is not offered.", status_code=422)
        return self.repository.update(chat_model=model)

    async def installed_models(self) -> list[str]:
        return (await self._installed())[0]

    def save_step(self, step: SetupStep) -> SetupState:
        return self.repository.update(step=step)

    def complete(self) -> SetupState:
        return self.repository.update(completed=True, step="ready")

    def prepare(self, chat_model: str) -> None:
        """Install the runtime if needed and download the models, in the background."""
        if self.preparing:
            return
        self._error = None
        self._task = asyncio.create_task(self._prepare(chat_model), name="setup-prepare")

    async def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.runtime.cancel_install()
        await self.chat_downloader.stop()
        await self.knowledge.downloader.stop()
        self._error = ("setup_cancelled", "Stopped. Continue whenever you are ready.")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self.chat_downloader.stop()

    async def _prepare(self, chat_model: str) -> None:
        try:
            if not await self._runtime_ready():
                return
            installed = {_full(n) for n in (await self._installed())[0]}
            for name, downloader in (
                (chat_model, self.chat_downloader),
                (self.knowledge.indexer.model, self.knowledge.downloader),
            ):
                if _full(name) in installed:
                    continue
                if not downloader.running:
                    downloader.start(name)
                while downloader.running:  # noqa: ASYNC110 - the downloader has no event
                    await asyncio.sleep(0.5)
                if downloader.state.status != "completed":
                    self._error = (
                        downloader.state.error_code or "download_failed",
                        downloader.state.error_message or "The download did not finish.",
                    )
                    return
            # The search model may have just arrived: let indexing pick it up.
            self.knowledge.changed()
            logger.info("Setup: runtime and models are ready")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Setup preparation failed")
            self._error = ("setup_failed", "Preparation failed unexpectedly. See the log.")

    async def _runtime_ready(self) -> bool:
        status = self.runtime.status()
        if status.state == "not_installed":
            if not self.runtime.install():
                self._error = ("runtime_install_failed", "The AI runtime cannot be installed.")
                return False
        elif status.state == "unsupported":
            self._error = (
                "runtime_unsupported",
                "Install Ollama from ollama.com on this computer, then press Retry.",
            )
            return False
        elif status.state == "stopped":
            await self.runtime.start()
        elif status.state in ("unmanaged", "external") and not (await self._installed())[1]:
            # Not LocalMind's to start: say so at once instead of waiting.
            self._error = (
                "ai_runtime_unavailable",
                "The AI runtime (Ollama) is not running. Start it, then press Retry.",
            )
            return False
        deadline = asyncio.get_running_loop().time() + _RUNTIME_WAIT_SECONDS
        while True:
            status = self.runtime.status()
            if status.state in ("downloading", "installing"):
                # The wait for the runtime to answer starts once it is installed.
                deadline = asyncio.get_running_loop().time() + _RUNTIME_WAIT_SECONDS
                await asyncio.sleep(0.5)
                continue
            if (await self._installed())[1]:
                return True
            if status.state in ("not_installed", "failed") and status.error_code:
                self._error = (status.error_code, status.error_message or "")
                return False
            if asyncio.get_running_loop().time() > deadline:
                self._error = ("ai_runtime_unavailable", "The AI runtime did not start.")
                return False
            await asyncio.sleep(0.5)

    async def _installed(self) -> tuple[list[str], bool]:
        """(installed model names, whether the runtime answered)."""
        try:
            return await self.provider.installed_models(), True
        except ProviderError:
            return [], False


def _full(name: str) -> str:
    return name if ":" in name else f"{name}:latest"
