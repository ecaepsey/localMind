from fastapi import APIRouter

from localmind.api.deps import JobsServiceDep
from localmind.modules.jobs.schemas import (
    CancelResultSchema,
    JobsOverviewSchema,
    RetryResultSchema,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("")
async def jobs_overview(service: JobsServiceDep) -> JobsOverviewSchema:
    """Unfinished extraction and indexing work, with totals and the paused flag."""
    return JobsOverviewSchema.from_domain(await service.overview())


@router.post("/pause")
async def pause_processing(service: JobsServiceDep) -> JobsOverviewSchema:
    """Let running work finish and start nothing new until resumed (survives restarts)."""
    await service.pause()
    return JobsOverviewSchema.from_domain(await service.overview())


@router.post("/resume")
async def resume_processing(service: JobsServiceDep) -> JobsOverviewSchema:
    await service.resume()
    return JobsOverviewSchema.from_domain(await service.overview())


@router.post("/retry-failed")
async def retry_failed(service: JobsServiceDep) -> RetryResultSchema:
    extraction, indexing = await service.retry_failed()
    return RetryResultSchema(extraction=extraction, indexing=indexing)


@router.post("/cancel-queued")
async def cancel_queued(service: JobsServiceDep) -> CancelResultSchema:
    return CancelResultSchema(cancelled=await service.cancel_queued())
