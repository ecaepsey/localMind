"""Finishing or undoing an in-app update, run by the new version's launcher.

`updates/pending.json` is written just before the installer runs. When the new version's
server answers, the update is recorded as successful. If it cannot start, the launcher
restores the backup made before the update and reinstalls the previous version from the
installer kept in `updates/installers`, then reports the rollback once it runs again.
"""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from localmind.desktop.processes import start_detached

logger = logging.getLogger("localmind.launcher")

PENDING = Path("updates") / "pending.json"
LAST_RESULT = Path("updates") / "last-update.json"


def _pending(data_dir: Path, version: str) -> dict[str, str] | None:
    try:
        pending = json.loads((data_dir / PENDING).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(pending, dict) or pending.get("to_version") != version:
        return None
    return {str(k): str(v) for k, v in pending.items()}


def _record(data_dir: Path, pending: dict[str, str], result: str, detail: str = "") -> None:
    (data_dir / LAST_RESULT).write_text(
        json.dumps(
            {
                "result": result,
                "from_version": pending.get("from_version", ""),
                "to_version": pending.get("to_version", ""),
                "detail": detail,
                "finished_at": datetime.now(UTC).isoformat(),
            },
            indent=1,
        )
    )
    (data_dir / PENDING).unlink(missing_ok=True)


def update_started(data_dir: Path, version: str) -> None:
    """The new version runs: the update succeeded."""
    pending = _pending(data_dir, version)
    if pending is not None:
        _record(data_dir, pending, "succeeded")
        logger.info("Updated from %s to %s", pending.get("from_version"), version)


def roll_back_failed_update(data_dir: Path, database: Path, documents: Path, version: str) -> bool:
    """The new version cannot start: restore the data and reinstall the previous version.
    Returns False if no update was in progress (nothing to undo)."""
    pending = _pending(data_dir, version)
    if pending is None:
        return False
    from localmind.modules.backup.archive import ArchiveError
    from localmind.modules.backup.service import restore_offline

    logger.error("Version %s does not start; rolling back the update", version)
    backup = data_dir / "backups" / pending.get("backup", "")
    try:
        if backup.is_file():
            restore_offline(backup, database, documents, data_dir)
    except (ArchiveError, OSError) as exc:
        logger.error("Could not restore the backup from before the update: %s", exc)
        _record(data_dir, pending, "rollback_failed", "backup could not be restored")
        return True
    installer = Path(pending.get("previous_installer", ""))
    if not installer.is_file():
        _record(data_dir, pending, "rollback_failed", "previous installer missing")
        return True
    _record(data_dir, pending, "rolled_back")
    start_detached([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RESTART=1"])
    logger.info("Reinstalling %s from %s", pending.get("from_version"), installer.name)
    return True
