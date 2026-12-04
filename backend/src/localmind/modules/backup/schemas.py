"""API schemas for backup and restore. Mirrored in frontend/src/api/types.ts."""

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict

from localmind.modules.backup.archive import Manifest
from localmind.modules.backup.service import (
    BackupInfo,
    OperationKind,
    OperationState,
    OperationStatus,
)


class BackupSchema(BaseModel):
    name: str
    size_bytes: int
    created_at: datetime | None
    app_version: str | None
    schema_version: int | None
    includes_conversations: bool | None
    documents: int | None
    # Set when the file cannot be restored (not a LocalMind backup, too new, damaged).
    error_code: str | None
    error_message: str | None

    @classmethod
    def from_domain(cls, b: BackupInfo) -> Self:
        return cls(
            name=b.name,
            size_bytes=b.size_bytes,
            created_at=b.created_at,
            app_version=b.app_version,
            schema_version=b.schema_version,
            includes_conversations=b.includes_conversations,
            documents=b.documents,
            error_code=b.error_code,
            error_message=b.error_message,
        )


class OperationSchema(BaseModel):
    kind: OperationKind | None
    state: OperationState
    # backup: snapshot, copying; restore: verifying, safety_backup, extracting, checking,
    # waiting, replacing.
    stage: str | None
    progress: float | None
    backup_name: str | None
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def from_domain(cls, s: OperationStatus) -> Self:
        return cls(
            kind=s.kind,
            state=s.state,
            stage=s.stage,
            progress=s.progress,
            backup_name=s.backup_name,
            error_code=s.error_code,
            error_message=s.error_message,
            started_at=s.started_at,
            finished_at=s.finished_at,
        )


class BackupListSchema(BaseModel):
    items: list[BackupSchema]
    operation: OperationSchema
    estimated_backup_bytes: int
    disk_free_bytes: int | None
    max_upload_bytes: int


class CreateBackupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_conversations: bool = True


class RestoreRequest(BaseModel):
    """`confirm` must be true: restoring replaces all current data."""

    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class VerificationSchema(BaseModel):
    name: str
    valid: Literal[True]
    app_version: str
    schema_version: int
    created_at: datetime
    includes_conversations: bool
    documents: int
    files: int
    total_bytes: int
    missing_files: int

    @classmethod
    def from_manifest(cls, name: str, m: Manifest) -> Self:
        return cls(
            name=name,
            valid=True,
            app_version=m.app_version,
            schema_version=m.schema_version,
            created_at=m.created_at,
            includes_conversations=m.includes_conversations,
            documents=m.documents,
            files=len(m.files),
            total_bytes=m.total_bytes,
            missing_files=len(m.missing_files),
        )
