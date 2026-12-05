from fastapi import APIRouter

from localmind.api.deps import UpdateServiceDep
from localmind.core.errors import AppError
from localmind.modules.updates.schemas import InstallRequest, UpdateStatusSchema

router = APIRouter(prefix="/updates", tags=["updates"])


@router.get("")
async def update_status(service: UpdateServiceDep) -> UpdateStatusSchema:
    """The last check's result and the download state; never contacts the internet."""
    return UpdateStatusSchema.from_domain(service.status)


@router.post("/check")
async def check_for_updates(service: UpdateServiceDep) -> UpdateStatusSchema:
    """Ask the release server for the latest version (needs the internet)."""
    return UpdateStatusSchema.from_domain(await service.check())


@router.post("/download", status_code=202)
async def download_update(service: UpdateServiceDep) -> UpdateStatusSchema:
    return UpdateStatusSchema.from_domain(service.start_download())


@router.post("/install", status_code=202)
async def install_update(body: InstallRequest, service: UpdateServiceDep) -> UpdateStatusSchema:
    """Back up the data, then hand over to the installer, which restarts LocalMind."""
    if not body.confirm:
        raise AppError("confirmation_required", "Confirm installing the update.", status_code=422)
    return UpdateStatusSchema.from_domain(await service.install())
