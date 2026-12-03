"""Cross-site request protection for the unauthenticated localhost API.

A web page on another site can make the browser send "simple" requests (a POST with a form or
multipart body, no custom headers) to 127.0.0.1 without a CORS preflight. Without this check
any website could, for example, upload documents into the knowledge base. Browsers always send
`Origin` on cross-origin POST, PUT, PATCH and DELETE, so a state-changing API request whose
Origin does not match the Host it was sent to is rejected. Requests without Origin (curl,
scripts on this machine) are allowed; they are not driven by a web page.
"""

import json
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Receive, Scope, Send

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class SameOriginMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] not in SAFE_METHODS
            and scope["path"].startswith("/api/")
            and not _same_origin(scope)
        ):
            body = json.dumps(
                {
                    "error": {
                        "code": "cross_origin_request",
                        "message": "Requests from other websites are not allowed.",
                        "retryable": False,
                    }
                }
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def _same_origin(scope: Scope) -> bool:
    headers = dict(scope["headers"])
    origin = headers.get(b"origin")
    if origin is None:
        return True
    host = headers.get(b"host", b"").decode("latin-1").lower()
    parts = urlsplit(origin.decode("latin-1").lower())
    # "null" (sandboxed frames, file://) has no netloc and never matches.
    return parts.scheme in {"http", "https"} and bool(parts.netloc) and parts.netloc == host
