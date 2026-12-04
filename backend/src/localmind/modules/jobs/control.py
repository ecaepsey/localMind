"""Pause and resume background processing (extraction and indexing), kept across restarts.

Pausing lets the current document or batch finish and starts nothing new. Chat is never
paused: it does not go through the background queue.
"""

import asyncio
import logging

from localmind.db import Database

logger = logging.getLogger(__name__)

_PAUSED_KEY = "processing_paused"


class ProcessingControl:
    def __init__(self, db: Database | None = None) -> None:
        self._db = db
        self._resumed = asyncio.Event()
        self._resumed.set()

    @property
    def paused(self) -> bool:
        return not self._resumed.is_set()

    async def load(self) -> None:
        """Restore the paused flag saved before the last shutdown."""
        if self._db is None:
            return
        paused = await asyncio.to_thread(self._read)
        if paused:
            self._resumed.clear()
            logger.info("Background processing is paused (since before the restart)")

    async def pause(self) -> None:
        self._resumed.clear()
        await self._save(True)
        logger.info("Background processing paused")

    async def resume(self) -> None:
        self._resumed.set()
        await self._save(False)
        logger.info("Background processing resumed")

    async def wait_resumed(self) -> None:
        await self._resumed.wait()

    def _read(self) -> bool:
        assert self._db is not None
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT value FROM app_state WHERE key = ?", (_PAUSED_KEY,)
            ).fetchone()
        return row is not None and row[0] == "1"

    async def _save(self, paused: bool) -> None:
        if self._db is None:
            return
        db = self._db

        def write() -> None:
            with db.transaction() as conn:
                conn.execute(
                    "INSERT INTO app_state (key, value) VALUES (?, ?) "
                    "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                    (_PAUSED_KEY, "1" if paused else "0"),
                )

        await asyncio.to_thread(write)
