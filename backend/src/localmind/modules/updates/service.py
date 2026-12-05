"""In-app updates (Phase 7): check when asked (online), show release notes, download and verify
the installer, back up the data, and hand over to the installer.

Normal use never needs the internet; nothing is checked or downloaded in the background.
Installing writes `updates/pending.json`; the new version's launcher marks the update
successful once it runs, or rolls back (restores the backup and reinstalls the previous
version from the kept installer) if it cannot start. See desktop/update_recovery.py.
"""

import asyncio
import hashlib
import json
import logging
import sys
import urllib.request
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from localmind import __version__
from localmind.core.errors import AppError
from localmind.desktop.processes import start_detached
from localmind.modules.backup.service import BackupService
from localmind.modules.updates.release import Release, ReleaseError, newer, public_key, verify

logger = logging.getLogger(__name__)

PENDING_FILE = "pending.json"
LAST_RESULT_FILE = "last-update.json"
# Installers kept for rolling back (the installer copies itself here on every install).
KEEP_INSTALLERS = 3
_TIMEOUT_SECONDS = 20
_CHUNK = 1024 * 1024
_DOWNLOAD_FAILED = (
    "The update could not be downloaded. Check the internet connection and try again."
)

DownloadStatus = Literal["idle", "downloading", "ready", "failed"]


@dataclass(frozen=True, slots=True)
class UpdateStatus:
    current_version: str
    enabled: bool
    # Installing needs the installed Windows app.
    can_install: bool
    checked_at: datetime | None = None
    release: Release | None = None
    available: bool = False
    error_code: str | None = None
    error_message: str | None = None
    download: DownloadStatus = "idle"
    downloaded_bytes: int = 0
    # The outcome of the last update, reported once by the new version (or after a rollback).
    last_result: dict[str, str] | None = None


class UpdateService:
    def __init__(self, update_url: str, data_dir: Path, backups: BackupService) -> None:
        self.update_url = update_url
        self.folder = data_dir / "updates"
        self.backups = backups
        self.status = UpdateStatus(
            current_version=__version__,
            enabled=bool(update_url and public_key()),
            can_install=sys.platform == "win32" and bool(getattr(sys, "frozen", False)),
            last_result=_read_json(self.folder / LAST_RESULT_FILE),
        )
        self._download: asyncio.Task[None] | None = None
        self._installer: Path | None = None

    async def check(self) -> UpdateStatus:
        if not self.status.enabled:
            raise AppError("updates_disabled", "Update checks are not configured.", status_code=409)
        try:
            release = await asyncio.to_thread(self._fetch_release)
        except ReleaseError as exc:
            self.status = replace(
                self.status, checked_at=_now(), error_code=exc.code, error_message=exc.message
            )
            return self.status
        self.status = replace(
            self.status,
            checked_at=_now(),
            release=release,
            available=newer(release.version, __version__),
            error_code=None,
            error_message=None,
        )
        logger.info("Update check: current %s, latest %s", __version__, release.version)
        return self.status

    def start_download(self) -> UpdateStatus:
        release = self.status.release
        if release is None or not self.status.available:
            raise AppError("no_update", "There is no newer version to download.", status_code=409)
        if self._download is not None and not self._download.done():
            return self.status
        self.status = replace(
            self.status, download="downloading", downloaded_bytes=0, error_code=None
        )
        self._download = asyncio.create_task(self._fetch_installer(release), name="update-download")
        return self.status

    async def install(self) -> UpdateStatus:
        release = self.status.release
        if not self.status.can_install:
            raise AppError(
                "update_install_unsupported",
                "Updates are installed by the Windows app only.",
                status_code=409,
            )
        if release is None or self.status.download != "ready" or self._installer is None:
            raise AppError("update_not_downloaded", "Download the update first.", status_code=409)
        # The data is saved first, so a failed update can be undone.
        backup = await self.backups.create_now("before-update")
        previous = self.folder / "installers" / f"LocalMind-Setup-{__version__}.exe"
        pending = {
            "from_version": __version__,
            "to_version": release.version,
            "backup": backup,
            "previous_installer": str(previous) if previous.exists() else "",
            "started_at": _now().isoformat(),
        }
        await asyncio.to_thread(_write_json, self.folder / PENDING_FILE, pending)
        logger.info("Installing update %s (backup %s)", release.version, backup)
        start_detached(
            [str(self._installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RESTART=1"]
        )
        return self.status

    def _fetch_release(self) -> Release:
        manifest = _get(self.update_url)
        signature = _get(f"{self.update_url}.sig")
        return verify(manifest, signature, public_key())

    async def _fetch_installer(self, release: Release) -> None:
        target = self.folder / f"LocalMind-Setup-{release.version}.exe"
        partial = target.with_suffix(".part")
        try:
            await asyncio.to_thread(self._download_to, release, partial)
            partial.replace(target)
        except (OSError, ReleaseError) as exc:
            partial.unlink(missing_ok=True)
            code = exc.code if isinstance(exc, ReleaseError) else "update_download_failed"
            message = exc.message if isinstance(exc, ReleaseError) else _DOWNLOAD_FAILED
            self.status = replace(
                self.status, download="failed", error_code=code, error_message=message
            )
            return
        self._installer = target
        self.status = replace(self.status, download="ready")
        logger.info("Update %s downloaded and verified", release.version)

    def _download_to(self, release: Release, partial: Path) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        digest, done = hashlib.sha256(), 0
        # HTTPS URL from release information whose signature was verified.
        url = release.installer_url
        with (
            urllib.request.urlopen(url, timeout=_TIMEOUT_SECONDS) as response,  # noqa: S310
            partial.open("wb") as out,
        ):
            while data := response.read(_CHUNK):
                done += len(data)
                if done > release.size:
                    raise ReleaseError(
                        "update_corrupted", "The downloaded update is larger than announced."
                    )
                digest.update(data)
                out.write(data)
                self.status = replace(self.status, downloaded_bytes=done)
        if done != release.size or digest.hexdigest() != release.sha256:
            raise ReleaseError("update_corrupted", "The downloaded update failed verification.")

    def prune_installers(self) -> None:
        """Keep the newest few installers for rollback."""
        folder = self.folder / "installers"
        if not folder.is_dir():
            return
        kept = sorted(folder.glob("LocalMind-Setup-*.exe"), key=lambda p: p.stat().st_mtime)
        for old in kept[:-KEEP_INSTALLERS]:
            old.unlink(missing_ok=True)


def _get(url: str) -> bytes:
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ReleaseError("update_info_invalid", "The update address must use HTTPS.")
    try:
        # Fixed release address from the configuration (HTTPS).
        with urllib.request.urlopen(url, timeout=_TIMEOUT_SECONDS) as response:  # noqa: S310
            return bytes(response.read(1024 * 1024))
    except OSError:
        raise ReleaseError(
            "update_check_failed",
            "Could not reach the update server. Check the internet connection.",
        ) from None


def _read_json(path: Path) -> dict[str, str] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else None


def _write_json(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1))
    temporary.replace(path)


def _now() -> datetime:
    return datetime.now(UTC)
