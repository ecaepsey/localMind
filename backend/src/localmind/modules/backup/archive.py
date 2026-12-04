"""The backup archive: a ZIP file with a manifest, a consistent copy of the database and the
original documents. AI model weights are never included (they belong to Ollama).

    manifest.json                       format, versions, checksum and size of every file
    database/localmind.db               SQLite online-backup snapshot (settings, assistants,
                                        collections, chunks, search indexes, conversations)
    documents/{id}/original[-x].{ext}   stored originals, under their generated names

Archives are untrusted input when restored: nothing is extracted until every member name and
checksum was checked and the declared sizes fit on the disk (the caller checks free space
against `Manifest.total_bytes`); extraction stops at each member's declared size and writes
only to paths built from the validated names, never from the archive's own paths (no
`extractall`).
"""

import hashlib
import json
import re
import sqlite3
import stat
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FORMAT = "localmind-backup"
FORMAT_VERSION = 1
MANIFEST = "manifest.json"
DATABASE_MEMBER = "database/localmind.db"
_DOCUMENT_MEMBER = re.compile(
    r"^documents/([0-9a-f]{32})/(original(?:-[0-9a-f]{12})?\.(?:pdf|md|txt))$"
)
_MANIFEST_MAX_BYTES = 50 * 1024 * 1024
_CHUNK = 1024 * 1024

Progress = Callable[[int, int], None]


class ArchiveError(Exception):
    """The archive is not a valid LocalMind backup; `code` says why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class ArchiveFile:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Manifest:
    app_version: str
    schema_version: int
    created_at: datetime
    includes_conversations: bool
    documents: int
    files: tuple[ArchiveFile, ...]
    missing_files: tuple[str, ...] = ()

    @property
    def total_bytes(self) -> int:
        return sum(f.size for f in self.files)

    def to_json(self) -> bytes:
        return json.dumps(
            {
                "format": FORMAT,
                "format_version": FORMAT_VERSION,
                "app_version": self.app_version,
                "schema_version": self.schema_version,
                "created_at": self.created_at.isoformat(),
                "includes_conversations": self.includes_conversations,
                "documents": self.documents,
                "files": [{"path": f.path, "size": f.size, "sha256": f.sha256} for f in self.files],
                "missing_files": list(self.missing_files),
            },
            indent=1,
        ).encode()


# Creating


def snapshot_database(source: Path, target: Path, *, include_conversations: bool) -> None:
    """A consistent copy of the live database (SQLite online backup API, safe while the
    application keeps writing), optionally without conversations."""
    src = sqlite3.connect(source, timeout=30.0)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        if not include_conversations:
            dst.execute("PRAGMA foreign_keys = ON")
            # Citations and messages are removed with their conversations.
            dst.execute("DELETE FROM conversations")
            dst.commit()
        dst.execute("VACUUM")
    finally:
        dst.close()
        src.close()


def document_files(database: Path) -> list[tuple[str, str]]:
    """(document id, stored path) of every document in a database copy."""
    conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT id, storage_path FROM documents ORDER BY id").fetchall()
    finally:
        conn.close()
    return [(str(row[0]), str(row[1])) for row in rows]


def write_archive(
    target: Path,
    database: Path,
    documents: list[tuple[str, Path]],
    *,
    app_version: str,
    schema_version: int,
    include_conversations: bool,
    document_count: int,
    missing_files: list[str],
    progress: Progress | None = None,
) -> Manifest:
    """Write the archive. `documents` maps archive member names to files on disk."""
    members = [(DATABASE_MEMBER, database), *documents]
    total = sum(path.stat().st_size for _, path in members)
    done = 0
    files: list[ArchiveFile] = []
    with zipfile.ZipFile(target, "w", allowZip64=True) as archive:
        for name, path in members:
            # PDFs are already compressed; text and the database compress well.
            method = zipfile.ZIP_STORED if name.endswith(".pdf") else zipfile.ZIP_DEFLATED
            digest = hashlib.sha256()
            size = 0
            info = zipfile.ZipInfo(name, date_time=_zip_time())
            info.compress_type = method
            info.external_attr = 0o600 << 16
            with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as out:
                while data := source.read(_CHUNK):
                    digest.update(data)
                    out.write(data)
                    size += len(data)
                    done += len(data)
                    if progress:
                        progress(done, total)
            files.append(ArchiveFile(name, size, digest.hexdigest()))
        manifest = Manifest(
            app_version=app_version,
            schema_version=schema_version,
            created_at=datetime.now(UTC),
            includes_conversations=include_conversations,
            documents=document_count,
            files=tuple(files),
            missing_files=tuple(missing_files),
        )
        archive.writestr(MANIFEST, manifest.to_json(), compress_type=zipfile.ZIP_DEFLATED)
    return manifest


# Reading and validating


def read_manifest(path: Path) -> Manifest:
    """The manifest after structural checks of the archive (names, links, sizes); member
    checksums are verified by `verify_archive`."""
    try:
        with zipfile.ZipFile(path) as archive:
            return _checked_manifest(archive)
    except zipfile.BadZipFile:
        raise ArchiveError("backup_invalid", "The file is not a ZIP archive.") from None
    except OSError as exc:
        raise ArchiveError("backup_unreadable", f"The backup cannot be read: {exc}.") from None


def verify_archive(
    path: Path, *, max_schema_version: int, progress: Progress | None = None
) -> Manifest:
    """Full validation: structure, compatibility and the checksum of every member."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = _checked_manifest(archive)
            if manifest.schema_version > max_schema_version:
                raise ArchiveError(
                    "backup_too_new",
                    "This backup was made by a newer version of LocalMind. Update LocalMind "
                    "before restoring it.",
                )
            total, done = manifest.total_bytes, 0
            for entry in manifest.files:
                digest = hashlib.sha256()
                with archive.open(entry.path) as member:
                    while data := member.read(_CHUNK):
                        digest.update(data)
                        done += len(data)
                        if progress:
                            progress(done, total)
                if digest.hexdigest() != entry.sha256:
                    raise ArchiveError(
                        "backup_corrupted", f"The backup is damaged ({entry.path} changed)."
                    )
            return manifest
    except zipfile.BadZipFile as exc:
        raise ArchiveError("backup_corrupted", f"The backup is damaged: {exc}.") from None


def extract_archive(
    path: Path,
    manifest: Manifest,
    database_target: Path,
    documents_root: Path,
    progress: Progress | None = None,
) -> None:
    """Write the validated members to fresh locations. Member names were checked against
    strict patterns, and every target path is rebuilt from the parsed parts."""
    total, done = manifest.total_bytes, 0
    with zipfile.ZipFile(path) as archive:
        for entry in manifest.files:
            if entry.path == DATABASE_MEMBER:
                target = database_target
            else:
                match = _DOCUMENT_MEMBER.match(entry.path)
                assert match is not None  # checked by _checked_manifest
                folder = documents_root / match.group(1)
                folder.mkdir(mode=0o700, exist_ok=True)
                target = folder / match.group(2)
            digest = hashlib.sha256()
            written = 0
            with archive.open(entry.path) as member, _exclusive(target) as out:
                while data := member.read(_CHUNK):
                    written += len(data)
                    if written > entry.size:
                        raise ArchiveError("backup_corrupted", "A file is larger than recorded.")
                    digest.update(data)
                    out.write(data)
                    done += len(data)
                    if progress:
                        progress(done, total)
            if digest.hexdigest() != entry.sha256:
                raise ArchiveError("backup_corrupted", f"The backup is damaged ({entry.path}).")


def check_database(path: Path, manifest: Manifest) -> None:
    """The restored database must be intact, match the manifest and reference only files
    that are in the archive."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        result = [row[0] for row in conn.execute("PRAGMA integrity_check(5)")]
        if result != ["ok"]:
            raise ArchiveError("backup_corrupted", "The database in the backup is damaged.")
        version = conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
        ).fetchone()[0]
        if int(version) != manifest.schema_version:
            raise ArchiveError("backup_invalid", "The database does not match the manifest.")
        stored = {str(row[0]) for row in conn.execute("SELECT storage_path FROM documents")}
    except sqlite3.DatabaseError as exc:
        raise ArchiveError(
            "backup_corrupted", f"The database in the backup is damaged: {exc}."
        ) from None
    finally:
        conn.close()
    archived = {
        f.path.removeprefix("documents/") for f in manifest.files if f.path != DATABASE_MEMBER
    }
    absent = stored - archived - set(manifest.missing_files)
    if absent:
        raise ArchiveError(
            "backup_invalid", f"{len(absent)} document file(s) are missing from the backup."
        )


def _checked_manifest(archive: zipfile.ZipFile) -> Manifest:
    seen: set[str] = set()
    sizes: dict[str, int] = {}
    for info in archive.infolist():
        name = info.filename
        if name in seen:
            raise ArchiveError("backup_invalid", "The backup contains duplicate entries.")
        seen.add(name)
        if info.flag_bits & 0x1:
            raise ArchiveError("backup_invalid", "Encrypted backups are not supported.")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise ArchiveError(
                "backup_invalid", "The backup contains links, which are not allowed."
            )
        if name != MANIFEST and name != DATABASE_MEMBER and not _DOCUMENT_MEMBER.match(name):
            # Covers absolute paths, "..", backslashes and anything else unexpected.
            raise ArchiveError("backup_invalid", "The backup contains unexpected files.")
        sizes[name] = info.file_size
    if MANIFEST not in sizes or DATABASE_MEMBER not in sizes:
        raise ArchiveError("backup_invalid", "The file is not a LocalMind backup.")
    if sizes[MANIFEST] > _MANIFEST_MAX_BYTES:
        raise ArchiveError("backup_invalid", "The backup manifest is too large.")
    try:
        raw: Any = json.loads(archive.read(MANIFEST))
        if raw.get("format") != FORMAT:
            raise ArchiveError("backup_invalid", "The file is not a LocalMind backup.")
        if raw.get("format_version") != FORMAT_VERSION:
            raise ArchiveError(
                "backup_too_new", "This backup format is not supported by this LocalMind version."
            )
        files = tuple(
            ArchiveFile(str(f["path"]), int(f["size"]), str(f["sha256"])) for f in raw["files"]
        )
        manifest = Manifest(
            app_version=str(raw["app_version"]),
            schema_version=int(raw["schema_version"]),
            created_at=datetime.fromisoformat(raw["created_at"]),
            includes_conversations=bool(raw["includes_conversations"]),
            documents=int(raw["documents"]),
            files=files,
            missing_files=tuple(str(m) for m in raw.get("missing_files", [])),
        )
    except ArchiveError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ArchiveError("backup_invalid", "The backup manifest is unreadable.") from None
    listed = {f.path: f.size for f in manifest.files}
    if listed != {n: s for n, s in sizes.items() if n != MANIFEST}:
        raise ArchiveError("backup_invalid", "The backup contents do not match its manifest.")
    return manifest


class _exclusive:
    """Create a new file for writing; refuses to overwrite or follow an existing path."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self) -> Any:
        self.file = self.path.open("xb")
        return self.file

    def __exit__(self, *exc: object) -> None:
        self.file.close()


def _zip_time() -> tuple[int, int, int, int, int, int]:
    now = datetime.now(UTC)
    return (max(now.year, 1980), now.month, now.day, now.hour, now.minute, now.second)
