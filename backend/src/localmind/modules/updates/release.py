"""Signed release information (Phase 7, ADR 0010).

A release publishes three files next to each other:

    latest.json        {"version", "released_at", "notes": {"en", "ru"},
                        "installer": {"url", "sha256", "size"}}
    latest.json.sig    base64 Ed25519 signature of the exact bytes of latest.json
    LocalMind-Setup-<version>.exe

The app trusts only release information signed with the private key matching
`UPDATE_PUBLIC_KEY` (the key never leaves the release owner's machine), and installs only an
installer whose SHA-256 and size match the signed information. The download source can change
(`LOCALMIND_UPDATE_URL`) without changing what is trusted.
"""

import base64
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Public half of the release signing key (base64, 32 bytes), set by
# `python packaging/release/release.py keygen`. Empty: update checks are disabled.
UPDATE_PUBLIC_KEY = ""


class ReleaseError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    released_at: datetime | None
    installer_url: str
    sha256: str
    size: int
    notes: dict[str, str] = field(default_factory=dict)


def public_key() -> str:
    """The configured key; LOCALMIND_UPDATE_PUBLIC_KEY overrides it (tests, own servers)."""
    return os.environ.get("LOCALMIND_UPDATE_PUBLIC_KEY", UPDATE_PUBLIC_KEY).strip()


def verify(manifest: bytes, signature: bytes, key: str) -> Release:
    """The release described by `manifest`, if `signature` proves it was signed by `key`."""
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(
            base64.b64decode(signature.strip()), manifest
        )
    except (InvalidSignature, ValueError):
        raise ReleaseError(
            "update_signature_invalid", "The update information is not signed by LocalMind."
        ) from None
    try:
        raw = json.loads(manifest)
        installer = raw["installer"]
        url = str(installer["url"])
        if not url.startswith("https://"):
            raise ValueError("installer URL must use HTTPS")
        sha256 = str(installer["sha256"]).lower()
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError("bad checksum")
        notes = raw.get("notes") or {}
        return Release(
            version=str(raw["version"]),
            released_at=datetime.fromisoformat(raw["released_at"])
            if raw.get("released_at")
            else None,
            installer_url=url,
            sha256=sha256,
            size=int(installer["size"]),
            notes={str(k): str(v) for k, v in notes.items()} if isinstance(notes, dict) else {},
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise ReleaseError(
            "update_info_invalid", f"The update information is unreadable: {exc}"
        ) from None


def newer(candidate: str, current: str) -> bool:
    """Whether `candidate` is a later version than `current` ("0.2.0" > "0.1.10")."""

    def parts(version: str) -> tuple[int, ...]:
        numbers = re.findall(r"\d+", version.split("+")[0])
        return tuple(int(n) for n in numbers) or (0,)

    return parts(candidate) > parts(current)
