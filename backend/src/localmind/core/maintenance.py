"""Maintenance mode for restoring a backup: API requests are refused while the data is
replaced, and the restore waits until requests already running have finished."""

import asyncio
import json
import time

from starlette.types import ASGIApp, Receive, Scope, Send

from localmind.core.errors import AppError, error_body

# Still answered during maintenance, so the browser can follow the restore.
_ALLOWED = ("/api/v1/backups/status", "/api/v1/health")


class Maintenance:
    def __init__(self) -> None:
        self.active = False
        self.in_flight = 0

    async def enter(self, max_wait: float) -> bool:
        """Refuse new requests and wait for running ones. False (and maintenance left
        again) if they do not finish within `max_wait` seconds."""
        self.active = True
        deadline = time.monotonic() + max_wait
        while self.in_flight:
            if time.monotonic() > deadline:
                self.active = False
                return False
            await asyncio.sleep(0.05)
        return True

    def leave(self) -> None:
        self.active = False


class MaintenanceMiddleware:
    def __init__(self, app: ASGIApp, maintenance: Maintenance) -> None:
        self.app = app
        self.maintenance = maintenance

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or path in _ALLOWED:
            await self.app(scope, receive, send)
            return
        if self.maintenance.active:
            await _refuse(send)
            return
        self.maintenance.in_flight += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.maintenance.in_flight -= 1


async def _refuse(send: Send) -> None:
    body = json.dumps(
        error_body(
            AppError(
                "maintenance",
                "LocalMind is restoring a backup. Try again in a moment.",
                status_code=503,
                retryable=True,
            )
        )
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 503,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"retry-after", b"5"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
