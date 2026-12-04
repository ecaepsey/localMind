"""API schemas for the administration dashboard and system health. Mirrored in
frontend/src/api/types.ts."""

from typing import Self

from pydantic import BaseModel, ConfigDict

from localmind.modules.admin.resources import Resources
from localmind.modules.admin.service import (
    ChatModelStatus,
    DatabaseReport,
    Diagnostics,
    Health,
    HealthIssue,
    Overview,
    RepairAction,
    RuntimeInfo,
    Severity,
)
from localmind.modules.documents.schemas import DocumentStatsSchema
from localmind.modules.jobs.schemas import JobCountsSchema
from localmind.modules.knowledge.schemas import KnowledgeStatusSchema


class HealthIssueSchema(BaseModel):
    # A stable code the interface translates, e.g. "chat_model_missing".
    code: str
    severity: Severity
    count: int | None

    @classmethod
    def from_domain(cls, i: HealthIssue) -> Self:
        return cls(code=i.code, severity=i.severity, count=i.count)


class InstalledModelSchema(BaseModel):
    id: str
    size_bytes: int | None
    family: str | None
    parameter_size: str | None
    quantization: str | None


class RuntimeSchema(BaseModel):
    available: bool
    version: str | None
    detail: str | None
    chat_model: str
    chat_model_status: ChatModelStatus
    installed_models: list[InstalledModelSchema]

    @classmethod
    def from_domain(cls, r: RuntimeInfo) -> Self:
        return cls(
            available=r.available,
            version=r.version,
            detail=r.detail,
            chat_model=r.chat_model,
            chat_model_status=r.chat_model_status,
            installed_models=[
                InstalledModelSchema(
                    id=m.id,
                    size_bytes=m.size_bytes,
                    family=m.family,
                    parameter_size=m.parameter_size,
                    quantization=m.quantization,
                )
                for m in r.installed_models
            ],
        )


class JobTotalsSchema(BaseModel):
    paused: bool
    extraction: JobCountsSchema
    indexing: JobCountsSchema
    indexed_documents: int
    processed_documents: int


class OverviewSchema(BaseModel):
    health: Health
    issues: list[HealthIssueSchema]
    documents: DocumentStatsSchema
    collections: int
    assistants: int
    jobs: JobTotalsSchema
    knowledge: KnowledgeStatusSchema
    runtime: RuntimeSchema
    storage_bytes: int
    disk_free_bytes: int | None

    @classmethod
    def from_domain(cls, o: Overview) -> Self:
        return cls(
            health=o.health,
            issues=[HealthIssueSchema.from_domain(i) for i in o.issues],
            documents=DocumentStatsSchema.from_domain(o.documents),
            collections=o.collections,
            assistants=o.assistants,
            jobs=JobTotalsSchema(
                paused=o.jobs.paused,
                extraction=JobCountsSchema(**o.jobs.extraction),
                indexing=JobCountsSchema(**o.jobs.indexing),
                indexed_documents=o.jobs.indexed_documents,
                processed_documents=o.jobs.processed_documents,
            ),
            knowledge=KnowledgeStatusSchema.from_domain(o.knowledge),
            runtime=RuntimeSchema.from_domain(o.runtime),
            storage_bytes=o.storage_bytes,
            disk_free_bytes=o.disk_free_bytes,
        )


class ResourcesSchema(BaseModel):
    cpu_percent: float | None
    cpu_count: int | None
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    disk_total_bytes: int | None
    disk_free_bytes: int | None
    platform: str

    @classmethod
    def from_domain(cls, r: Resources) -> Self:
        return cls(
            cpu_percent=r.cpu_percent,
            cpu_count=r.cpu_count,
            memory_total_bytes=r.memory_total_bytes,
            memory_available_bytes=r.memory_available_bytes,
            disk_total_bytes=r.disk_total_bytes,
            disk_free_bytes=r.disk_free_bytes,
            platform=r.platform,
        )


class DatabaseReportSchema(BaseModel):
    schema_version: int
    database_bytes: int
    reclaimable_bytes: int
    vector_search_available: bool
    active_index_embeddings: int | None
    vector_rows: int | None
    keyword_missing: int
    keyword_extra: int
    documents_without_file: list[str]
    leftover_folders: int
    # PRAGMA quick_check messages; None unless a check was requested. ["ok"] when healthy.
    integrity: list[str] | None
    consistent: bool

    @classmethod
    def from_domain(cls, d: DatabaseReport) -> Self:
        return cls(
            schema_version=d.schema_version,
            database_bytes=d.database_bytes,
            reclaimable_bytes=d.reclaimable_bytes,
            vector_search_available=d.vector_search_available,
            active_index_embeddings=d.active_index_embeddings,
            vector_rows=d.vector_rows,
            keyword_missing=d.keyword_missing,
            keyword_extra=d.keyword_extra,
            documents_without_file=d.documents_without_file,
            leftover_folders=d.leftover_folders,
            integrity=d.integrity,
            consistent=d.consistent,
        )


class DiagnosticsSchema(BaseModel):
    version: str
    python_version: str
    # Shown in the advanced section so an administrator can find the data.
    data_dir: str
    documents_dir: str
    health: Health
    issues: list[HealthIssueSchema]
    runtime: RuntimeSchema
    knowledge: KnowledgeStatusSchema
    resources: ResourcesSchema
    database: DatabaseReportSchema
    documents_bytes: int
    backups_bytes: int

    @classmethod
    def from_domain(cls, d: Diagnostics) -> Self:
        return cls(
            version=d.version,
            python_version=d.python_version,
            data_dir=d.data_dir,
            documents_dir=d.documents_dir,
            health=d.health,
            issues=[HealthIssueSchema.from_domain(i) for i in d.issues],
            runtime=RuntimeSchema.from_domain(d.runtime),
            knowledge=KnowledgeStatusSchema.from_domain(d.knowledge),
            resources=ResourcesSchema.from_domain(d.resources),
            database=DatabaseReportSchema.from_domain(d.database),
            documents_bytes=d.documents_bytes,
            backups_bytes=d.backups_bytes,
        )


class RepairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: RepairAction


class RepairResult(BaseModel):
    action: RepairAction
    count: int
