"""API schemas for updates. Mirrored in frontend/src/api/types.ts."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict

from localmind.modules.updates.service import DownloadStatus, UpdateStatus


class ReleaseSchema(BaseModel):
    version: str
    released_at: datetime | None
    size: int
    notes: dict[str, str]


class UpdateStatusSchema(BaseModel):
    current_version: str
    # False when no update source or signing key is configured.
    enabled: bool
    can_install: bool
    checked_at: datetime | None
    release: ReleaseSchema | None
    available: bool
    error_code: str | None
    error_message: str | None
    download: DownloadStatus
    downloaded_bytes: int
    # {"result": "succeeded" | "rolled_back" | "rollback_failed", "from_version", "to_version", ...}
    last_result: dict[str, str] | None

    @classmethod
    def from_domain(cls, s: UpdateStatus) -> Self:
        release = s.release
        return cls(
            current_version=s.current_version,
            enabled=s.enabled,
            can_install=s.can_install,
            checked_at=s.checked_at,
            release=ReleaseSchema(
                version=release.version,
                released_at=release.released_at,
                size=release.size,
                notes=release.notes,
            )
            if release
            else None,
            available=s.available,
            error_code=s.error_code,
            error_message=s.error_message,
            download=s.download,
            downloaded_bytes=s.downloaded_bytes,
            last_result=s.last_result,
        )


class InstallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: bool
