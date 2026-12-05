"""API schemas for the setup wizard and the desktop app. Mirrored in frontend/src/api/types.ts."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from localmind.modules.knowledge.schemas import DownloadSchema
from localmind.modules.setup.hardware import Hardware
from localmind.modules.setup.service import ModelReadiness, SetupStatus
from localmind.modules.setup.state import SetupStep
from localmind.providers.runtime import RuntimeState


class GpuSchema(BaseModel):
    name: str
    memory_bytes: int | None
    vendor: str


class HardwareSchema(BaseModel):
    os: str
    os_version: str
    architecture: str
    cpu: str
    cpu_cores: int | None
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    disk_free_bytes: int | None
    gpus: list[GpuSchema]

    @classmethod
    def from_domain(cls, h: Hardware) -> Self:
        return cls(
            os=h.os,
            os_version=h.os_version,
            architecture=h.architecture,
            cpu=h.cpu,
            cpu_cores=h.cpu_cores,
            memory_total_bytes=h.memory_total_bytes,
            memory_available_bytes=h.memory_available_bytes,
            disk_free_bytes=h.disk_free_bytes,
            gpus=[
                GpuSchema(name=g.name, memory_bytes=g.memory_bytes, vendor=g.vendor) for g in h.gpus
            ],
        )


class ModelOptionSchema(BaseModel):
    name: str
    size_bytes: int
    min_memory_bytes: int
    experimental: bool
    installed: bool


class RecommendationSchema(BaseModel):
    chat_model: str
    options: list[ModelOptionSchema]
    # Codes: memory_insufficient, memory_low, disk_low, architecture_unsupported, cpu_only.
    warnings: list[str]
    download_bytes: int


class RuntimeSchema(BaseModel):
    state: RuntimeState
    private: bool
    version: str | None
    reachable: bool
    download_bytes: int
    download_total: int | None
    error_code: str | None
    error_message: str | None


class ModelReadinessSchema(BaseModel):
    name: str
    installed: bool
    download: DownloadSchema

    @classmethod
    def from_domain(cls, m: ModelReadiness) -> Self:
        return cls(
            name=m.name, installed=m.installed, download=DownloadSchema.from_domain(m.download)
        )


class SetupStatusSchema(BaseModel):
    completed: bool
    step: SetupStep
    hardware: HardwareSchema
    recommendation: RecommendationSchema
    runtime: RuntimeSchema
    chat_model: ModelReadinessSchema
    embedding_model: ModelReadinessSchema
    preparing: bool
    # Runtime reachable and both models installed.
    ready: bool
    error_code: str | None
    error_message: str | None

    @classmethod
    def from_domain(cls, s: SetupStatus) -> Self:
        installed = set(s.recommendation.installed)
        return cls(
            completed=s.state.completed,
            step=s.state.step,
            hardware=HardwareSchema.from_domain(s.hardware),
            recommendation=RecommendationSchema(
                chat_model=s.recommendation.chat_model,
                options=[
                    ModelOptionSchema(
                        name=m.name,
                        size_bytes=m.size_bytes,
                        min_memory_bytes=m.min_memory_bytes,
                        experimental=m.experimental,
                        installed=m.name in installed,
                    )
                    for m in s.recommendation.options
                ],
                warnings=s.recommendation.warnings,
                download_bytes=s.recommendation.download_bytes,
            ),
            runtime=RuntimeSchema(
                state=s.runtime.state,
                private=s.runtime.private,
                version=s.runtime.version,
                reachable=s.runtime_reachable,
                download_bytes=s.runtime.download_bytes,
                download_total=s.runtime.download_total,
                error_code=s.runtime.error_code,
                error_message=s.runtime.error_message,
            ),
            chat_model=ModelReadinessSchema.from_domain(s.chat_model),
            embedding_model=ModelReadinessSchema.from_domain(s.embedding_model),
            preparing=s.preparing,
            ready=s.ready,
            error_code=s.error_code,
            error_message=s.error_message,
        )


class SetupStateSchema(BaseModel):
    completed: bool
    step: SetupStep


class ChooseModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=100)


class StepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: SetupStep


class DesktopInfoSchema(BaseModel):
    version: str
    # True in the installed app (LocalMind manages the AI runtime and can quit).
    managed: bool
    autostart_supported: bool
    autostart_enabled: bool


class AutostartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
