"""Administration overview, diagnostics and repairs (Phase 6).

Everything here reads state that other modules own (documents, knowledge, jobs, assistants,
the AI runtime) and turns it into one health verdict with plain issue codes that the UI
translates. Repairs reuse those modules' own operations.
"""

import asyncio
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from localmind import __version__
from localmind.core.config import Settings
from localmind.db import Database
from localmind.modules.admin.resources import Resources, disk_free, resources
from localmind.modules.assistant.models import Assistant
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.collections.repository import CollectionRepository
from localmind.modules.documents.models import DocumentStats
from localmind.modules.documents.service import DocumentService
from localmind.modules.jobs.service import JobsOverview, JobsService
from localmind.modules.knowledge.service import KnowledgeService, KnowledgeStatus
from localmind.providers.base import AIProvider, ModelInfo, ProviderError

logger = logging.getLogger(__name__)

Severity = Literal["problem", "attention", "info"]
Health = Literal["good", "attention", "problem"]
ChatModelStatus = Literal["ok", "not_installed", "unknown"]
RepairAction = Literal[
    "rebuild_keyword_index", "rebuild_vector_index", "remove_leftover_files", "compact_database"
]
# Free space inside the database file worth reclaiming (reported as an issue above this).
RECLAIMABLE_ISSUE_BYTES = 100 * 1024 * 1024

# Free disk space below these limits is reported.
LOW_DISK_PROBLEM_BYTES = 1 * 1024**3
LOW_DISK_ATTENTION_BYTES = 5 * 1024**3


@dataclass(frozen=True, slots=True)
class HealthIssue:
    code: str
    severity: Severity
    count: int | None = None


@dataclass(frozen=True, slots=True)
class RuntimeInfo:
    available: bool
    version: str | None
    detail: str | None
    chat_model: str
    chat_model_status: ChatModelStatus
    installed_models: list[ModelInfo]


@dataclass(frozen=True, slots=True)
class Overview:
    health: Health
    issues: list[HealthIssue]
    documents: DocumentStats
    collections: int
    assistants: int
    jobs: JobsOverview
    knowledge: KnowledgeStatus
    runtime: RuntimeInfo
    storage_bytes: int
    disk_free_bytes: int | None


@dataclass(frozen=True, slots=True)
class DatabaseReport:
    schema_version: int
    database_bytes: int
    # Free pages inside the database file (left by deleted data); "compact" returns them.
    reclaimable_bytes: int
    vector_search_available: bool
    active_index_embeddings: int | None
    vector_rows: int | None
    keyword_missing: int
    keyword_extra: int
    documents_without_file: list[str]
    leftover_folders: int
    # None until an integrity check is run explicitly.
    integrity: list[str] | None = None

    @property
    def consistent(self) -> bool:
        return (
            not self.keyword_missing
            and not self.keyword_extra
            and not self.documents_without_file
            and (self.vector_rows is None or self.vector_rows == self.active_index_embeddings)
            and (self.integrity is None or self.integrity == ["ok"])
        )


@dataclass(frozen=True, slots=True)
class Diagnostics:
    version: str
    python_version: str
    data_dir: str
    documents_dir: str
    issues: list[HealthIssue]
    health: Health
    runtime: RuntimeInfo
    knowledge: KnowledgeStatus
    resources: Resources
    database: DatabaseReport
    documents_bytes: int
    backups_bytes: int


class AdminService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        provider: AIProvider,
        documents: DocumentService,
        knowledge: KnowledgeService,
        jobs: JobsService,
        backups_dir: Path,
    ) -> None:
        self.settings = settings
        self.db = db
        self.provider = provider
        self.documents = documents
        self.knowledge = knowledge
        self.jobs = jobs
        self.backups_dir = backups_dir

    async def overview(self) -> Overview:
        runtime, knowledge, jobs = await asyncio.gather(
            self._runtime(), self.knowledge.status(), self.jobs.overview()
        )

        def load() -> tuple[DocumentStats, int, int, list[str], int, int | None]:
            collections = CollectionRepository(self.db)
            assistants = ConfigRepository(self.db).list_assistants()
            empty_assistants = _assistants_without_documents(collections, assistants)
            stats = self.documents.repository.stats()
            storage = stats.total_bytes + _database_bytes(self.db.path)
            return (
                stats,
                len(collections.list_collections()),
                len(assistants),
                empty_assistants,
                storage,
                disk_free(self.settings.resolved_data_dir()),
            )

        stats, collections, assistants, empty, storage, free = await asyncio.to_thread(load)
        issues = _issues(runtime, knowledge, jobs, stats, free, empty)
        return Overview(
            health=_verdict(issues),
            issues=issues,
            documents=stats,
            collections=collections,
            assistants=assistants,
            jobs=jobs,
            knowledge=knowledge,
            runtime=runtime,
            storage_bytes=storage,
            disk_free_bytes=free,
        )

    async def diagnostics(self, *, integrity: bool = False) -> Diagnostics:
        overview = await self.overview()
        data_dir = self.settings.resolved_data_dir()
        machine, database = await asyncio.gather(
            asyncio.to_thread(resources, data_dir),
            asyncio.to_thread(self._database_report, overview.knowledge, integrity),
        )
        documents_bytes, backups_bytes = await asyncio.to_thread(
            lambda: (self.documents.storage.size_bytes(), _folder_bytes(self.backups_dir))
        )
        issues = list(overview.issues)
        if database.documents_without_file:
            issues.append(
                HealthIssue("files_missing", "problem", len(database.documents_without_file))
            )
        if database.integrity not in (None, ["ok"]):
            issues.append(HealthIssue("database_damaged", "problem"))
        elif not database.consistent:
            issues.append(HealthIssue("indexes_inconsistent", "attention"))
        if database.leftover_folders:
            issues.append(HealthIssue("leftover_files", "info", database.leftover_folders))
        if database.reclaimable_bytes >= RECLAIMABLE_ISSUE_BYTES:
            issues.append(
                HealthIssue("database_reclaimable", "info", database.reclaimable_bytes // 1024**2)
            )
        return Diagnostics(
            version=__version__,
            python_version=sys.version.split()[0],
            data_dir=str(data_dir),
            documents_dir=str(self.settings.resolved_documents_dir()),
            issues=issues,
            health=_verdict(issues),
            runtime=overview.runtime,
            knowledge=overview.knowledge,
            resources=machine,
            database=database,
            documents_bytes=documents_bytes,
            backups_bytes=backups_bytes,
        )

    async def repair(self, action: RepairAction) -> int:
        """Run one recovery action; returns how many items it rebuilt or removed."""
        store = self.knowledge.store
        if action == "rebuild_keyword_index":
            count = await asyncio.to_thread(store.rebuild_keyword_index)
        elif action == "rebuild_vector_index":
            active = await asyncio.to_thread(store.active)
            count = await asyncio.to_thread(store.rebuild_vector_table, active) if active else 0
        elif action == "compact_database":
            count = await self._compact()
        else:
            ids = await asyncio.to_thread(self.documents.repository.ids)
            count = await asyncio.to_thread(self.documents.storage.remove_orphans, ids)
        logger.info("Repair %s: %d item(s)", action, count)
        return count

    async def _compact(self) -> int:
        """VACUUM the database; returns the bytes freed. Background processing is paused
        meanwhile, since VACUUM holds the write lock until it finishes."""
        control = self.jobs.control
        was_paused = control.paused
        if not was_paused:
            await control.pause()
        try:
            before = _database_bytes(self.db.path)

            def vacuum() -> None:
                with self.db.connection() as conn:
                    conn.execute("VACUUM")
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

            await asyncio.to_thread(vacuum)
            return max(before - _database_bytes(self.db.path), 0)
        finally:
            if not was_paused:
                await self.jobs.resume()

    async def _runtime(self) -> RuntimeInfo:
        health = await self.provider.health_check()
        models: list[ModelInfo] = []
        status: ChatModelStatus = "unknown"
        if health.available:
            try:
                models = await self.provider.list_models()
            except ProviderError:
                pass
            else:
                installed = {_model_name(m.id) for m in models}
                wanted = _model_name(self.settings.default_model)
                status = "ok" if wanted in installed else "not_installed"
        return RuntimeInfo(
            available=health.available,
            version=health.version,
            detail=health.detail,
            chat_model=self.settings.default_model,
            chat_model_status=status,
            installed_models=models,
        )

    def _database_report(self, knowledge: KnowledgeStatus, integrity: bool) -> DatabaseReport:
        store = self.knowledge.store
        active = knowledge.active_index
        missing, extra = store.keyword_index_gaps()
        documents = self.documents
        without_file = []
        for document_id, storage_path in documents.repository.storage_paths():
            try:
                path = documents.storage.path(storage_path)
            except ValueError:
                path = None
            if path is None or not path.is_file():
                without_file.append(document_id)
        check: list[str] | None = None
        if integrity:
            with self.db.transaction() as conn:
                check = [str(row[0]) for row in conn.execute("PRAGMA quick_check(20)")]
        with self.db.transaction() as conn:
            page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
            free_pages = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        return DatabaseReport(
            schema_version=self.db.schema_version(),
            database_bytes=_database_bytes(self.db.path),
            reclaimable_bytes=page_size * free_pages,
            vector_search_available=self.db.vector_search_available,
            active_index_embeddings=knowledge.active_embeddings if active else None,
            vector_rows=store.vector_row_count(active) if active else None,
            keyword_missing=missing,
            keyword_extra=extra,
            documents_without_file=without_file,
            leftover_folders=len(documents.storage.orphan_folders(documents.repository.ids())),
            integrity=check,
        )


def _issues(
    runtime: RuntimeInfo,
    knowledge: KnowledgeStatus,
    jobs: JobsOverview,
    stats: DocumentStats,
    free: int | None,
    empty_assistants: list[str],
) -> list[HealthIssue]:
    issues: list[HealthIssue] = []
    if not runtime.available:
        issues.append(HealthIssue("ai_runtime_unavailable", "problem"))
    elif runtime.chat_model_status == "not_installed":
        issues.append(HealthIssue("chat_model_missing", "problem"))
    model_state = knowledge.model.state
    if model_state == "missing":
        issues.append(HealthIssue("embedding_model_missing", "attention"))
    elif model_state in ("unavailable", "unsupported") and runtime.available:
        issues.append(HealthIssue("embedding_model_unavailable", "attention"))
    if not knowledge.vector_search_available:
        issues.append(HealthIssue("vector_search_unavailable", "attention"))
    if jobs.extraction.get("failed"):
        issues.append(HealthIssue("processing_failed", "attention", jobs.extraction["failed"]))
    if jobs.indexing.get("failed"):
        issues.append(HealthIssue("indexing_failed", "attention", jobs.indexing["failed"]))
    if jobs.paused:
        issues.append(HealthIssue("processing_paused", "attention"))
    if free is not None and free < LOW_DISK_PROBLEM_BYTES:
        issues.append(HealthIssue("low_disk_space", "problem"))
    elif free is not None and free < LOW_DISK_ATTENTION_BYTES:
        issues.append(HealthIssue("low_disk_space", "attention"))
    if empty_assistants:
        issues.append(
            HealthIssue("assistant_without_documents", "attention", len(empty_assistants))
        )
    if stats.total == 0:
        issues.append(HealthIssue("knowledge_base_empty", "info"))
    return issues


def _verdict(issues: list[HealthIssue]) -> Health:
    severities = {i.severity for i in issues}
    if "problem" in severities:
        return "problem"
    return "attention" if "attention" in severities else "good"


def _assistants_without_documents(
    collections: CollectionRepository, assistants: list[Assistant]
) -> list[str]:
    """Names of assistants limited to collections that hold no ready document."""
    ready = {c.id: c.ready_count for c in collections.list_collections()}
    return [
        a.configuration.name or str(a.id)
        for a in assistants
        if a.knowledge.mode != "general"
        and a.collection_ids is not None
        and not any(ready.get(c, 0) for c in a.collection_ids)
    ]


def _database_bytes(path: Path) -> int:
    total = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            total += Path(f"{path}{suffix}").stat().st_size
        except OSError:
            continue
    return total


def _folder_bytes(folder: Path) -> int:
    total = 0
    if folder.is_dir():
        for path in folder.rglob("*"):
            try:
                if path.is_file():
                    total += path.stat().st_size
            except OSError:
                continue
    return total


def _model_name(name: str) -> str:
    return name if ":" in name else f"{name}:latest"
