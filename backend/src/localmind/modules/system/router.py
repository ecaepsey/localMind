from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from localmind import __version__
from localmind.api.deps import ProviderDep, SettingsDep
from localmind.providers.base import ProviderError

router = APIRouter(tags=["system"])


class ComponentStatus(BaseModel):
    status: Literal["ok", "unavailable"]
    version: str | None = None
    detail: str | None = None


class ActiveModelStatus(BaseModel):
    name: str
    status: Literal["ok", "not_installed", "unknown"]


class HealthComponents(BaseModel):
    backend: ComponentStatus
    ai_runtime: ComponentStatus
    active_model: ActiveModelStatus


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    components: HealthComponents


class ModelOut(BaseModel):
    id: str
    size_bytes: int | None
    family: str | None
    parameter_size: str | None
    quantization: str | None


class ModelsResponse(BaseModel):
    models: list[ModelOut]
    active: str


def normalize_model_name(name: str) -> str:
    """Ollama treats an untagged model name as `:latest`."""
    return name if ":" in name else f"{name}:latest"


@router.get("/health")
async def health(settings: SettingsDep, provider: ProviderDep) -> HealthResponse:
    runtime = await provider.health_check()
    model_status: Literal["ok", "not_installed", "unknown"] = "unknown"
    if runtime.available:
        try:
            installed = {normalize_model_name(m.id) for m in await provider.list_models()}
        except ProviderError:
            pass
        else:
            wanted = normalize_model_name(settings.default_model)
            model_status = "ok" if wanted in installed else "not_installed"
    healthy = runtime.available and model_status == "ok"
    return HealthResponse(
        status="ok" if healthy else "degraded",
        version=__version__,
        components=HealthComponents(
            backend=ComponentStatus(status="ok", version=__version__),
            ai_runtime=ComponentStatus(
                status="ok" if runtime.available else "unavailable",
                version=runtime.version,
                detail=runtime.detail,
            ),
            active_model=ActiveModelStatus(name=settings.default_model, status=model_status),
        ),
    )


@router.get("/models")
async def list_models(settings: SettingsDep, provider: ProviderDep) -> ModelsResponse:
    models = await provider.list_models()
    return ModelsResponse(
        models=[
            ModelOut(
                id=m.id,
                size_bytes=m.size_bytes,
                family=m.family,
                parameter_size=m.parameter_size,
                quantization=m.quantization,
            )
            for m in models
        ],
        active=settings.default_model,
    )
