from fastapi import APIRouter

from localmind.api.deps import AdminServiceDep
from localmind.modules.admin.schemas import (
    DiagnosticsSchema,
    OverviewSchema,
    RepairRequest,
    RepairResult,
)

router = APIRouter(tags=["administration"])


@router.get("/admin/overview")
async def overview(service: AdminServiceDep) -> OverviewSchema:
    """The dashboard: documents, processing, indexing, models and one health verdict."""
    return OverviewSchema.from_domain(await service.overview())


@router.get("/system/diagnostics")
async def diagnostics(service: AdminServiceDep) -> DiagnosticsSchema:
    """System health: runtime and models, resources, storage, database and index checks."""
    return DiagnosticsSchema.from_domain(await service.diagnostics())


@router.post("/system/checks")
async def run_checks(service: AdminServiceDep) -> DiagnosticsSchema:
    """Diagnostics plus a database integrity check (takes longer on large databases)."""
    return DiagnosticsSchema.from_domain(await service.diagnostics(integrity=True))


@router.post("/system/repair")
async def repair(body: RepairRequest, service: AdminServiceDep) -> RepairResult:
    return RepairResult(action=body.action, count=await service.repair(body.action))
