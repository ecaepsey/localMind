"""Replacing the live data with restored data, so that a failure at any point leaves the
previous data in place.

Every step is a rename next to the live location (same file system, so it is atomic and needs
no extra space). A state file records the plan before anything moves; if the application
stops in the middle, `recover_interrupted_restore` puts the previous data back at the next
start. The previous data is deleted only after the restored data was opened successfully.
"""

import json
import logging
import os
import shutil
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

STATE_FILE = "restore-state.json"
_DB_SUFFIXES = ("", "-wal", "-shm")


@dataclass(frozen=True, slots=True)
class SwapPlan:
    live_db: str
    live_docs: str
    staged_db: str
    staged_docs: str
    previous_dir: str  # holds the previous database files
    previous_docs: str


def plan(data_dir: Path, live_db: Path, live_docs: Path, token: str) -> SwapPlan:
    return SwapPlan(
        live_db=str(live_db),
        live_docs=str(live_docs),
        staged_db=str(data_dir / f".restore-{token}" / live_db.name),
        staged_docs=str(live_docs.parent / f".{live_docs.name}-restore-{token}"),
        previous_dir=str(data_dir / f".previous-{token}"),
        previous_docs=str(live_docs.parent / f".{live_docs.name}-previous-{token}"),
    )


def swap_in(data_dir: Path, p: SwapPlan) -> None:
    """Move the live data aside and the staged data into place. Raises after rolling back
    if any step fails. All database connections must be closed."""
    (data_dir / STATE_FILE).write_text(json.dumps(asdict(p)))
    try:
        live_db = Path(p.live_db)
        _checkpoint(live_db)
        previous = Path(p.previous_dir)
        previous.mkdir(mode=0o700)
        for suffix in _DB_SUFFIXES:
            source = Path(f"{live_db}{suffix}")
            if source.exists():
                os.replace(source, previous / f"{live_db.name}{suffix}")
        if Path(p.live_docs).exists():
            os.replace(p.live_docs, p.previous_docs)
        os.replace(p.staged_db, live_db)
        os.replace(p.staged_docs, p.live_docs)
    except BaseException:
        roll_back(data_dir, p)
        raise


def roll_back(data_dir: Path, p: SwapPlan) -> None:
    """Put the previous data back (whatever step was reached) and remove restored files."""
    live_db, previous = Path(p.live_db), Path(p.previous_dir)
    if (previous / live_db.name).exists():
        for suffix in _DB_SUFFIXES:
            Path(f"{live_db}{suffix}").unlink(missing_ok=True)
        for suffix in _DB_SUFFIXES:
            moved = previous / f"{live_db.name}{suffix}"
            if moved.exists():
                os.replace(moved, Path(f"{live_db}{suffix}"))
    if Path(p.previous_docs).exists():
        if Path(p.live_docs).exists():
            shutil.rmtree(p.live_docs, ignore_errors=True)
        os.replace(p.previous_docs, p.live_docs)
    cleanup(data_dir, p)
    logger.warning("Restore rolled back; the previous data is in place")


def finish(data_dir: Path, p: SwapPlan) -> None:
    """The restored data works: forget the previous data."""
    cleanup(data_dir, p)


def recover_interrupted_restore(data_dir: Path) -> bool:
    """At startup: undo a restore that stopped half-way. True if one was rolled back."""
    state = data_dir / STATE_FILE
    if not state.exists():
        return False
    try:
        p = SwapPlan(**json.loads(state.read_text()))
    except (OSError, ValueError, TypeError):
        logger.error("Unreadable %s; leaving the data as it is", STATE_FILE)
        return False
    logger.warning("A restore was interrupted; putting the previous data back")
    roll_back(data_dir, p)
    return True


def cleanup(data_dir: Path, p: SwapPlan) -> None:
    for folder in (
        Path(p.staged_db).parent,
        Path(p.staged_docs),
        Path(p.previous_dir),
        Path(p.previous_docs),
    ):
        shutil.rmtree(folder, ignore_errors=True)
    (data_dir / STATE_FILE).unlink(missing_ok=True)


def _checkpoint(database: Path) -> None:
    """Fold the write-ahead log into the database file so the files can be moved."""
    if not database.exists():
        return
    conn = sqlite3.connect(database)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()
