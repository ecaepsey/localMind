"""Original files on disk. Names are generated; user-supplied names never reach a path.

Layout under the documents directory:
    .incoming/{random}.part         uploads being received
    {document_id}/original{.ext}    stored originals
Directories are created owner-only (0700) and files owner-read/write (0600) on POSIX. On
Windows the per-user application data folder already restricts access.
"""

import hashlib
import logging
import os
import re
import shutil
import time
import uuid
from collections.abc import Collection
from pathlib import Path
from typing import Self

logger = logging.getLogger(__name__)

INCOMING_DIR = ".incoming"
_DOCUMENT_ID = re.compile(r"^[0-9a-f]{32}$")
# Folders younger than this are never treated as left over (see `orphan_folders`).
_ORPHAN_MIN_AGE_SECONDS = 600
# Bytes kept from the start of an upload for content checks.
HEAD_BYTES = 8192


class FileTooLargeError(Exception):
    pass


def new_document_id() -> str:
    return uuid.uuid4().hex


class IncomingFile:
    """An upload being written: hashed and size-limited as bytes arrive."""

    def __init__(self, path: Path, max_bytes: int) -> None:
        self.path = path
        self.max_bytes = max_bytes
        self.size = 0
        self.head = b""
        self._sha256 = hashlib.sha256()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        self._file = os.fdopen(fd, "wb")

    def write(self, data: bytes) -> None:
        self.size += len(data)
        if self.size > self.max_bytes:
            raise FileTooLargeError
        if len(self.head) < HEAD_BYTES:
            self.head += data[: HEAD_BYTES - len(self.head)]
        self._sha256.update(data)
        self._file.write(data)

    @property
    def checksum(self) -> str:
        return self._sha256.hexdigest()

    def close(self) -> None:
        if not self._file.closed:
            self._file.close()

    def discard(self) -> None:
        self.close()
        self.path.unlink(missing_ok=True)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        # Anything not moved into place by DocumentStorage.store() is removed.
        self.discard()


class DocumentStorage:
    def __init__(self, root: Path) -> None:
        self.root = root

    def ensure(self) -> None:
        for directory in (self.root, self.root / INCOMING_DIR):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def incoming(self, max_bytes: int) -> IncomingFile:
        self.ensure()
        return IncomingFile(self.root / INCOMING_DIR / f"{uuid.uuid4().hex}.part", max_bytes)

    def store(self, incoming: IncomingFile, document_id: str, extension: str) -> str:
        """Move a complete upload into place; returns its path relative to the root."""
        incoming.close()
        directory = self._document_dir(document_id)
        directory.mkdir(mode=0o700)
        relative = f"{document_id}/original{extension}"
        os.replace(incoming.path, self.root / relative)
        return relative

    def store_replacement(self, incoming: IncomingFile, document_id: str, extension: str) -> str:
        """Move a new version of a document's original next to the current one, under a new
        name, so the current file stays valid until the database points at the new one."""
        incoming.close()
        directory = self._document_dir(document_id)
        directory.mkdir(mode=0o700, exist_ok=True)
        relative = f"{document_id}/original-{uuid.uuid4().hex[:12]}{extension}"
        os.replace(incoming.path, self.root / relative)
        return relative

    def delete_file(self, relative: str) -> None:
        """Remove one stored file (a replaced version); failures are only logged."""
        try:
            self.path(relative).unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            logger.warning("Could not remove a replaced file: %s", type(exc).__name__)

    def path(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError("Path outside the documents directory")
        return path

    def read(self, relative: str) -> bytes:
        return self.path(relative).read_bytes()

    def delete(self, document_id: str) -> bool:
        """Remove a document's files. False if they could not be removed (e.g. still open on
        Windows); the startup sweep removes them later."""
        directory = self._document_dir(document_id)
        try:
            shutil.rmtree(directory)
        except FileNotFoundError:
            return True
        except OSError as exc:
            logger.warning("Could not remove files of document %s: %s", document_id, exc)
            return False
        return True

    def sweep(self, known_ids: Collection[str]) -> int:
        """Remove partial uploads and folders of documents that no longer exist."""
        self.ensure()
        removed = 0
        for part in (self.root / INCOMING_DIR).iterdir():
            part.unlink(missing_ok=True)
            removed += 1
        for entry in self.root.iterdir():
            if entry.is_dir() and _DOCUMENT_ID.match(entry.name) and entry.name not in known_ids:
                removed += self.delete(entry.name)
        return removed

    def orphan_folders(self, known_ids: Collection[str]) -> list[str]:
        """Folders of documents that no longer exist in the database. Recently changed
        folders are skipped: an upload creates its folder just before its database row."""
        if not self.root.is_dir():
            return []
        cutoff = time.time() - _ORPHAN_MIN_AGE_SECONDS
        found = []
        for entry in self.root.iterdir():
            if not (entry.is_dir() and _DOCUMENT_ID.match(entry.name)):
                continue
            if entry.name in known_ids:
                continue
            try:
                if entry.stat().st_mtime > cutoff:
                    continue
            except OSError:
                continue
            found.append(entry.name)
        return sorted(found)

    def remove_orphans(self, known_ids: Collection[str]) -> int:
        """Remove folders of deleted documents. Unlike `sweep`, uploads in progress are left
        alone, so this is safe while the application runs."""
        return sum(self.delete(name) for name in self.orphan_folders(known_ids))

    def size_bytes(self) -> int:
        total = 0
        if self.root.is_dir():
            for path in self.root.rglob("*"):
                try:
                    if path.is_file():
                        total += path.stat().st_size
                except OSError:
                    continue
        return total

    def _document_dir(self, document_id: str) -> Path:
        if not _DOCUMENT_ID.match(document_id):
            raise ValueError("Invalid document id")
        return self.root / document_id
