import asyncio
from typing import Annotated

from fastapi import APIRouter, Path, Request, Response
from fastapi.responses import FileResponse

from localmind.api.deps import BackupServiceDep
from localmind.modules.admin.resources import disk_free
from localmind.modules.backup.schemas import (
    BackupListSchema,
    BackupSchema,
    CreateBackupRequest,
    OperationSchema,
    RestoreRequest,
    VerificationSchema,
)

router = APIRouter(prefix="/backups", tags=["backups"])

BackupName = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,120}\.zip$")]


@router.get("")
async def list_backups(service: BackupServiceDep) -> BackupListSchema:
    items, estimate, free = await asyncio.to_thread(
        lambda: (
            service.list_backups(),
            service.estimate_backup_bytes(),
            disk_free(service.data_dir),
        )
    )
    return BackupListSchema(
        items=[BackupSchema.from_domain(b) for b in items],
        operation=OperationSchema.from_domain(service.status),
        estimated_backup_bytes=estimate,
        disk_free_bytes=free,
        max_upload_bytes=service.max_upload_bytes,
    )


@router.post("", status_code=202)
async def create_backup(body: CreateBackupRequest, service: BackupServiceDep) -> OperationSchema:
    """Start a backup in the background; follow it with GET /backups/status."""
    return OperationSchema.from_domain(
        service.start_backup(include_conversations=body.include_conversations)
    )


@router.get("/status")
async def operation_status(service: BackupServiceDep) -> OperationSchema:
    """Answered during a restore too, so the browser can follow it."""
    return OperationSchema.from_domain(service.status)


@router.post("/upload", status_code=201)
async def upload_backup(request: Request, service: BackupServiceDep) -> BackupSchema:
    """Upload a backup file as the raw request body (for restoring)."""
    length = request.headers.get("content-length")
    info = await service.receive_upload(
        request.stream(), int(length) if length and length.isdigit() else None
    )
    return BackupSchema.from_domain(info)


@router.get("/{name}/download", response_class=FileResponse)
async def download_backup(name: BackupName, service: BackupServiceDep) -> FileResponse:
    path = await asyncio.to_thread(service.path, name)
    return FileResponse(
        path,
        media_type="application/zip",
        filename=name,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.post("/{name}/verify")
async def verify_backup(name: BackupName, service: BackupServiceDep) -> VerificationSchema:
    """Check every file of the backup against its checksum and its compatibility."""
    return VerificationSchema.from_manifest(name, await service.verify(name))


@router.post("/{name}/restore", status_code=202)
async def restore_backup(
    name: BackupName, body: RestoreRequest, service: BackupServiceDep
) -> OperationSchema:
    """Replace all current data with the backup. The current data is backed up first."""
    return OperationSchema.from_domain(service.start_restore(name))


@router.delete("/{name}", status_code=204)
async def delete_backup(name: BackupName, service: BackupServiceDep) -> Response:
    await asyncio.to_thread(service.delete, name)
    return Response(status_code=204)
