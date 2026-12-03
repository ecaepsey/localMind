"""Tracks foreground work (chat generations) so background work can step aside.

Chat and embeddings share one AI runtime and often one CPU or GPU. The indexer waits for
chat to finish between batches, up to a limit so indexing is never starved completely.
"""

import asyncio
from collections.abc import AsyncGenerator


class ActivityTracker:
    def __init__(self) -> None:
        self._active = 0
        self._idle = asyncio.Event()
        self._idle.set()

    @property
    def busy(self) -> bool:
        return self._active > 0

    def begin(self) -> None:
        self._active += 1
        self._idle.clear()

    def end(self) -> None:
        self._active = max(0, self._active - 1)
        if self._active == 0:
            self._idle.set()

    async def wait_idle(self, max_wait: float) -> bool:
        """Wait until no foreground work runs, at most `max_wait` seconds. True if idle."""
        try:
            await asyncio.wait_for(self._idle.wait(), max_wait)
        except TimeoutError:
            return False
        return True

    async def track(self, stream: AsyncGenerator[bytes, None]) -> AsyncGenerator[bytes, None]:
        """Pass `stream` through, ending the activity (already begun) when it finishes."""
        try:
            async for item in stream:
                yield item
        finally:
            self.end()
            await stream.aclose()
