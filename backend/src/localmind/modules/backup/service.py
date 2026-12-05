"""Local backup and restore (Phase 6). Backups are ZIP files in `<data dir>/backups`; they can
be downloaded, and uploaded again to restore. Nothing leaves the computer.

One operation runs at a time, in the background, with progress for the browser.

- Backup: an online snapshot of the database (consistent while chat and processing go on)
  plus the original files. Uploading, replacing and deleting documents is refused while the
  files are copied, so the snapshot and the files match. Documents still being processed
  are processed again after a restore.
- Restore: the archive is verified, the current data is backed up automatically, the backup
  is extracted next to the live data and checked, and only then LocalMind pauses requests,
  stops background work and swaps the data (swap.py). Any failure leaves or puts the
  previous data back.
"""

import asyncio
import logging
import re
import tempfile
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from localmind import __version__
from localmind.core.activity import ActivityTracker
from localmind.core.errors import AppError
from localmind.core.maintenance import Maintenance
from localmind.db import Database
from localmind.db.migrations import MIGRATIONS
from localmind.modules.admin.resources import disk_free
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.backup import swap
from localmind.modules.backup.archive import (
    ArchiveError,
    Manifest,
    check_database,
    document_files,
    extract_archive,
    read_manifest,
    snapshot_database,
    verify_archive,
    write_archive,
)
from localmind.modules.documents.service import DocumentService
from localmind.modules.jobs.control import ProcessingControl
from localmind.modules.knowledge.service import KnowledgeService

logger = logging.getLogger(__name__)

OperationKind = Literal["backup", "restore"]
OperationState = Literal["idle", "running", "succeeded", "failed"]
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,120}\.zip$")
# Kept free on the disk beyond what an operation needs.
_DISK_MARGIN_BYTES = 200 * 1024 * 1024
# How long a restore waits for running requests (such as a chat answer) to finish.
_QUIET_TIMEOUT_SECONDS = 60.0
_CHUNK = 1024 * 1024


@dataclass(frozen=True, slots=True)
class BackupInfo:
    name: str
    size_bytes: int
    created_at: datetime | None
    app_version: str | None
    schema_version: int | None
    includes_conversations: bool | None
    documents: int | None
    # Why the archive cannot be restored, if its structure is already wrong.
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class OperationStatus:
    kind: OperationKind | None = None
    state: OperationState = "idle"
    stage: str | None = None
    progress: float | None = None
    backup_name: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class BackupService:
    def __init__(
        self,
        *,
        db: Database,
        documents: DocumentService,
        knowledge: KnowledgeService,
        control: ProcessingControl,
        activity: ActivityTracker,
        maintenance: Maintenance,
        backups_dir: Path,
        data_dir: Path,
        max_upload_bytes: int,
    ) -> None:
        self.db = db
        self.documents = documents
        self.knowledge = knowledge
        self.control = control
        self.activity = activity
        self.maintenance = maintenance
        self.backups_dir = backups_dir
        self.data_dir = data_dir
        self.max_upload_bytes = max_upload_bytes
        self.status = OperationStatus()
        self._task: asyncio.Task[None] | None = None
        self._copying_files = False

    # Listing

    def list_backups(self) -> list[BackupInfo]:
        if not self.backups_dir.is_dir():
            return []
        found = [self._info(p) for p in self.backups_dir.iterdir() if _NAME.match(p.name)]
        return sorted(
            found,
            key=lambda b: (b.created_at or datetime.min.replace(tzinfo=UTC), b.name),
            reverse=True,
        )

    def path(self, name: str) -> Path:
        if not _NAME.match(name):
            raise _not_found()
        path = self.backups_dir / name
        if not path.is_file():
            raise _not_found()
        return path

    def delete(self, name: str) -> None:
        path = self.path(name)
        if self.running and self.status.backup_name == name:
            raise _busy()
        path.unlink()
        logger.info("Backup %s deleted", name)

    def estimate_backup_bytes(self) -> int:
        """Upper bound of a new backup's size (database plus original files)."""
        stats = self.documents.repository.stats()
        return stats.total_bytes + sum(
            Path(f"{self.db.path}{s}").stat().st_size
            for s in ("", "-wal")
            if Path(f"{self.db.path}{s}").exists()
        )

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def refuse_file_changes(self) -> None:
        """Installed as `DocumentService.before_file_change`."""
        if self._copying_files:
            raise AppError(
                "backup_in_progress",
                "A backup is copying the documents. Try again when it has finished.",
                status_code=409,
                retryable=True,
            )

    # Backup

    def start_backup(self, *, include_conversations: bool) -> OperationStatus:
        self._ensure_idle()
        needed = self.estimate_backup_bytes() + _DISK_MARGIN_BYTES
        self._ensure_space(needed)
        self._begin("backup", "snapshot")
        self._task = asyncio.create_task(self._run_backup(include_conversations))
        return self.status

    async def create_now(self, prefix: str) -> str:
        """Back up everything (conversations included) and wait for it; used before updates."""
        self._ensure_idle()
        self._ensure_space(self.estimate_backup_bytes() + _DISK_MARGIN_BYTES)
        self._begin("backup", "snapshot")
        try:
            name = await self._create(True, prefix)
        except Exception as exc:
            self._fail(exc)
            raise
        self._succeed(name)
        return name

    async def _run_backup(self, include_conversations: bool) -> None:
        try:
            name = await self._create(include_conversations, "localmind-backup")
            self._succeed(name)
        except Exception as exc:
            self._fail(exc)

    async def _create(
        self, include_conversations: bool, prefix: str, stage: str = "copying"
    ) -> str:
        """Write a backup of the current data and return its name."""
        self.backups_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        suffix = "" if include_conversations else "-no-conversations"
        name = _unique(self.backups_dir, f"{prefix}-{stamp}{suffix}")
        started = time.monotonic()
        with tempfile.TemporaryDirectory(dir=self.backups_dir, prefix=".backup-") as tmp:
            snapshot = Path(tmp) / "localmind.db"
            self._copying_files = True
            try:
                await asyncio.to_thread(
                    snapshot_database,
                    self.db.path,
                    snapshot,
                    include_conversations=include_conversations,
                )
                self._stage(stage, 0)
                members, missing = await asyncio.to_thread(self._document_members, snapshot)
                partial = Path(tmp) / "backup.zip"
                manifest = await asyncio.to_thread(
                    write_archive,
                    partial,
                    snapshot,
                    members,
                    app_version=__version__,
                    schema_version=self.db.schema_version(),
                    include_conversations=include_conversations,
                    document_count=len(document_files(snapshot)),
                    missing_files=missing,
                    progress=self._progress,
                )
            finally:
                self._copying_files = False
            partial.replace(self.backups_dir / name)
        logger.info(
            "Backup %s created: %d documents, %d bytes in %.1f s%s",
            name,
            manifest.documents,
            (self.backups_dir / name).stat().st_size,
            time.monotonic() - started,
            f"; {len(missing)} missing file(s) skipped" if missing else "",
        )
        return name

    def _document_members(self, snapshot: Path) -> tuple[list[tuple[str, Path]], list[str]]:
        members, missing = [], []
        for _, stored in document_files(snapshot):
            try:
                path = self.documents.storage.path(stored)
            except ValueError:
                path = None
            if path is not None and path.is_file():
                members.append((f"documents/{stored}", path))
            else:
                missing.append(stored)
        return members, missing

    # Upload

    async def receive_upload(
        self, body: AsyncIterator[bytes], content_length: int | None
    ) -> BackupInfo:
        """Store an uploaded backup file after checking its structure."""
        self._ensure_idle()
        limit = self.max_upload_bytes
        free = disk_free(self.data_dir)
        if free is not None:
            limit = min(limit, max(free - _DISK_MARGIN_BYTES, 0))
        if content_length is not None and content_length > limit:
            raise _too_large(limit)
        self.backups_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        partial = self.backups_dir / f".upload-{uuid.uuid4().hex}.part"
        try:
            size = 0
            with partial.open("xb") as out:
                async for data in body:
                    size += len(data)
                    if size > limit:
                        raise _too_large(limit)
                    await asyncio.to_thread(out.write, data)
            if size == 0:
                raise AppError("file_empty", "The file is empty.")
            try:
                manifest = await asyncio.to_thread(read_manifest, partial)
            except ArchiveError as exc:
                raise AppError(exc.code, exc.message, status_code=422) from None
            stamp = manifest.created_at.strftime("%Y%m%d-%H%M%S")
            name = _unique(self.backups_dir, f"uploaded-{stamp}")
            partial.replace(self.backups_dir / name)
        finally:
            partial.unlink(missing_ok=True)
        logger.info("Backup %s uploaded (%d bytes)", name, size)
        return self._info(self.backups_dir / name)

    async def verify(self, name: str) -> Manifest:
        path = self.path(name)
        try:
            return await asyncio.to_thread(
                verify_archive, path, max_schema_version=_schema_version()
            )
        except ArchiveError as exc:
            raise AppError(exc.code, exc.message, status_code=422) from None

    # Restore

    def start_restore(self, name: str) -> OperationStatus:
        self._ensure_idle()
        path = self.path(name)
        self._begin("restore", "verifying", name)
        self._task = asyncio.create_task(self._run_restore(path))
        return self.status

    async def _run_restore(self, path: Path) -> None:
        token = uuid.uuid4().hex[:12]
        live_db, live_docs = self.db.path, self.documents.storage.root
        p = swap.plan(self.data_dir, live_db, live_docs, token)
        try:
            manifest = await asyncio.to_thread(
                verify_archive, path, max_schema_version=_schema_version(), progress=self._progress
            )
            # Room for the safety backup and the extracted data.
            self._ensure_space(
                manifest.total_bytes + self.estimate_backup_bytes() + _DISK_MARGIN_BYTES
            )

            self._stage("safety_backup", 0)
            safety = await self._create(True, "before-restore", "safety_backup")
            logger.info("Current data saved as %s before restoring", safety)

            self._stage("extracting", 0)
            await asyncio.to_thread(Path(p.staged_db).parent.mkdir, mode=0o700)
            await asyncio.to_thread(Path(p.staged_docs).mkdir, mode=0o700)
            await asyncio.to_thread(
                extract_archive,
                path,
                manifest,
                Path(p.staged_db),
                Path(p.staged_docs),
                self._progress,
            )
            self._stage("checking", None)
            await asyncio.to_thread(check_database, Path(p.staged_db), manifest)
            # Bring an older backup's database up to date before anything is replaced.
            await asyncio.to_thread(Database(Path(p.staged_db)).initialize)
        except BaseException as exc:
            await asyncio.to_thread(swap.cleanup, self.data_dir, p)
            self._fail(exc)
            if not isinstance(exc, Exception):
                raise
            return

        self._stage("waiting", None)
        if not await self.maintenance.enter(_QUIET_TIMEOUT_SECONDS):
            await asyncio.to_thread(swap.cleanup, self.data_dir, p)
            self._fail(
                AppError(
                    "restore_busy",
                    "LocalMind stayed busy (for example, an answer was being written). Try "
                    "again in a moment.",
                )
            )
            return
        try:
            self._stage("replacing", None)
            await self._stop_background()
            try:
                await asyncio.to_thread(swap.swap_in, self.data_dir, p)
                await self._start_background()
            except Exception:
                logger.exception("Restoring failed while replacing the data")
                await self._stop_background()
                await asyncio.to_thread(swap.roll_back, self.data_dir, p)
                await self._start_background()
                raise
            await asyncio.to_thread(swap.finish, self.data_dir, p)
            logger.info("Backup %s restored", path.name)
            self._succeed(path.name)
        except Exception as exc:
            self._fail(exc)
        finally:
            self.maintenance.leave()

    async def _stop_background(self) -> None:
        await self.knowledge.stop()
        await self.documents.processor.stop()

    async def _start_background(self) -> None:
        await asyncio.to_thread(self.db.initialize)
        await asyncio.to_thread(ConfigRepository(self.db).ensure_default_assistant)
        await self.control.load()
        await self.documents.processor.start()
        await self.knowledge.start()
        self.knowledge.changed()

    # Status

    def _ensure_idle(self) -> None:
        if self.running:
            raise _busy()

    def _ensure_space(self, needed: int) -> None:
        free = disk_free(self.data_dir)
        if free is not None and free < needed:
            raise AppError(
                "insufficient_disk_space",
                f"Not enough free disk space: about {needed // 1024**2} MB is needed and "
                f"{free // 1024**2} MB is free.",
                status_code=507,
                details={"needed_bytes": needed, "free_bytes": free},
            )

    def _begin(self, kind: OperationKind, stage: str, name: str | None = None) -> None:
        self.status = OperationStatus(
            kind=kind,
            state="running",
            stage=stage,
            progress=None,
            backup_name=name,
            started_at=datetime.now(UTC),
        )

    def _stage(self, stage: str, progress: float | None) -> None:
        self.status = replace(self.status, stage=stage, progress=progress)

    def _progress(self, done: int, total: int) -> None:
        self.status = replace(
            self.status, progress=round(done / total * 100, 1) if total else 100.0
        )

    def _succeed(self, name: str) -> None:
        self.status = replace(
            self.status,
            state="succeeded",
            stage=None,
            progress=100.0,
            backup_name=name,
            finished_at=datetime.now(UTC),
        )

    def _fail(self, exc: BaseException) -> None:
        if isinstance(exc, ArchiveError | AppError):
            code, message = exc.code, exc.message
        else:
            logger.error("Backup operation failed: %s", type(exc).__name__, exc_info=exc)
            code, message = "backup_failed", "The operation failed unexpectedly. See the log."
        self.status = replace(
            self.status,
            state="failed",
            error_code=code,
            error_message=message,
            finished_at=datetime.now(UTC),
        )

    def _info(self, path: Path) -> BackupInfo:
        size = path.stat().st_size
        try:
            m = read_manifest(path)
        except ArchiveError as exc:
            return BackupInfo(path.name, size, None, None, None, None, None, exc.code, exc.message)
        error = None
        if m.schema_version > _schema_version():
            error = ("backup_too_new", "This backup was made by a newer version of LocalMind.")
        return BackupInfo(
            path.name,
            size,
            m.created_at,
            m.app_version,
            m.schema_version,
            m.includes_conversations,
            m.documents,
            *(error or (None, None)),
        )


def _schema_version() -> int:
    return max(m.version for m in MIGRATIONS)


def _unique(folder: Path, stem: str) -> str:
    name, n = f"{stem}.zip", 1
    while (folder / name).exists():
        n += 1
        name = f"{stem}-{n}.zip"
    return name


def _busy() -> AppError:
    return AppError(
        "backup_busy",
        "Another backup or restore is running. Wait until it has finished.",
        status_code=409,
        retryable=True,
    )


def _not_found() -> AppError:
    return AppError("backup_not_found", "The backup does not exist.", status_code=404)


def _too_large(limit: int) -> AppError:
    return AppError(
        "file_too_large",
        f"The file is larger than the {limit // 1024**2} MB that can be accepted (upload limit "
        "or free disk space).",
        status_code=413,
    )


def restore_offline(archive: Path, database: Path, documents: Path, data_dir: Path) -> None:
    """Restore a backup while LocalMind is not running (rolling back a failed update). The
    database is left at the backup's version: the previous version reinstalled next opens it.
    Raises ArchiveError and leaves the data untouched if the backup cannot be used."""
    manifest = verify_archive(archive, max_schema_version=_schema_version())
    p = swap.plan(data_dir, database, documents, uuid.uuid4().hex[:12])
    try:
        Path(p.staged_db).parent.mkdir(mode=0o700)
        Path(p.staged_docs).mkdir(mode=0o700)
        extract_archive(archive, manifest, Path(p.staged_db), Path(p.staged_docs))
        check_database(Path(p.staged_db), manifest)
        swap.swap_in(data_dir, p)
    except BaseException:
        swap.cleanup(data_dir, p)
        raise
    swap.finish(data_dir, p)
