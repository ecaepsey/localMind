"""Server-Sent Events encoding for chat streams (event sequence: see rag/service.py)."""

import json


def encode_event(event: str, data: dict[str, object]) -> bytes:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n".encode()
