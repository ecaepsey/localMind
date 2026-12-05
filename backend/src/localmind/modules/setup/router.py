import asyncio

from fastapi import APIRouter, Request, Response

from localmind import __version__
from localmind.api.deps import SetupServiceDep
from localmind.core.errors import AppError
from localmind.desktop import autostart
from localmind.modules.setup.schemas import (
    AutostartRequest,
    ChooseModelRequest,
    DesktopInfoSchema,
    SetupStateSchema,
    SetupStatusSchema,
    StepRequest,
)
from localmind.modules.setup.state import apply_setup_choices

router = APIRouter(tags=["setup"])


@router.get("/setup/state")
async def setup_state(service: SetupServiceDep) -> SetupStateSchema:
    """Whether setup is finished and the saved step (cheap: no hardware probes)."""
    state = await asyncio.to_thread(service.repository.get)
    return SetupStateSchema(completed=state.completed, step=state.step)


@router.get("/setup/status")
async def setup_status(service: SetupServiceDep, refresh: bool = False) -> SetupStatusSchema:
    """Hardware, recommendation, runtime and model readiness, and the saved wizard step."""
    return SetupStatusSchema.from_domain(await service.status(refresh_hardware=refresh))


@router.post("/setup/model")
async def choose_model(
    body: ChooseModelRequest, request: Request, service: SetupServiceDep
) -> SetupStatusSchema:
    installed = await service.installed_models()
    await asyncio.to_thread(service.choose_model, body.model, installed)
    # Chat uses the new model from the next message on.
    request.app.state.settings = await asyncio.to_thread(
        apply_setup_choices, request.app.state.settings, request.app.state.database
    )
    return SetupStatusSchema.from_domain(await service.status())


@router.post("/setup/prepare", status_code=202)
async def prepare(service: SetupServiceDep) -> SetupStatusSchema:
    """Install the AI runtime if needed and download the chosen and the search model."""
    status = await service.status()
    service.prepare(status.chat_model.name)
    return SetupStatusSchema.from_domain(await service.status())


@router.post("/setup/cancel")
async def cancel(service: SetupServiceDep) -> SetupStatusSchema:
    await service.cancel()
    return SetupStatusSchema.from_domain(await service.status())


@router.put("/setup/step")
async def save_step(body: StepRequest, service: SetupServiceDep) -> Response:
    await asyncio.to_thread(service.save_step, body.step)
    return Response(status_code=204)


@router.post("/setup/complete")
async def complete(service: SetupServiceDep) -> SetupStatusSchema:
    await asyncio.to_thread(service.complete)
    return SetupStatusSchema.from_domain(await service.status())


# Desktop app


@router.get("/system/desktop")
async def desktop_info(request: Request) -> DesktopInfoSchema:
    return DesktopInfoSchema(
        version=__version__,
        managed=request.app.state.settings.managed_runtime,
        autostart_supported=autostart.supported(),
        autostart_enabled=await asyncio.to_thread(autostart.enabled),
    )


@router.put("/system/autostart")
async def set_autostart(body: AutostartRequest, request: Request) -> DesktopInfoSchema:
    if not autostart.supported():
        raise AppError(
            "autostart_unsupported",
            "Starting with Windows is available in the installed Windows app only.",
            status_code=409,
        )
    await asyncio.to_thread(autostart.set_enabled, body.enabled)
    return await desktop_info(request)


@router.post("/system/shutdown", status_code=202)
async def shutdown(request: Request) -> Response:
    """Quit LocalMind (installed app): finishes running requests, stops the private AI
    runtime and exits; the launcher does not restart it."""
    if not request.app.state.settings.managed_runtime:
        raise AppError(
            "shutdown_unavailable",
            "Quitting is available in the installed app only.",
            status_code=409,
        )
    server = getattr(request.app.state, "server", None)
    if server is None:
        raise AppError(
            "shutdown_unavailable", "This server cannot be stopped from here.", status_code=409
        )
    server.should_exit = True
    return Response(status_code=202)
