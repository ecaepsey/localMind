"""Phase 6 backup and restore: archive validation, round trip, rollback and recovery."""

import io
import json
import os
import socket
import stat
import time
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.modules.backup import swap
from localmind.modules.backup.archive import (
    ArchiveError,
    extract_archive,
    read_manifest,
    verify_archive,
)
from tests.test_administration_api import (
    API,
    TERMINAL,
    VACATION,
    assistant_body,
    create_collection,
    document,
    indexed,
    until,
    upload,
)
from tests.test_chat import parse_sse


def wait_operation(client: TestClient, seconds: float = 30) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        status = client.get(f"{API}/backups/status").json()
        if status["state"] != "running":
            return status  # type: ignore[no-any-return]
        time.sleep(0.05)
    raise AssertionError("backup operation did not finish")


def make_backup(client: TestClient, *, conversations: bool = True) -> str:
    response = client.post(f"{API}/backups", json={"include_conversations": conversations})
    assert response.status_code == 202, response.text
    status = wait_operation(client)
    assert status["state"] == "succeeded", status
    return str(status["backup_name"])


def chat(client: TestClient, message: str) -> str:
    events = parse_sse(
        client.post(
            f"{API}/chat/stream",
            json={"client_message_id": os.urandom(8).hex(), "message": message},
        ).text
    )
    return str(next(data for name, data in events if name == "start")["conversation_id"])


@pytest.fixture
def populated(client: TestClient) -> dict[str, Any]:
    terminal = upload(client, "terminal.md", TERMINAL)
    vacation = upload(client, "vacation.md", VACATION)
    for doc in (terminal, vacation):
        until(lambda doc=doc: indexed(client, doc))
    hr = create_collection(client, "HR")
    client.patch(f"{API}/documents/{vacation}", json={"collection_ids": [hr], "enabled": False})
    assistant = client.post(
        f"{API}/assistants", json=assistant_body(name="HR", collection_ids=[hr])
    )
    conversation = chat(client, "Hello")
    return {
        "terminal": terminal,
        "vacation": vacation,
        "hr": hr,
        "assistant": assistant.json()["id"],
        "conversation": conversation,
    }


# Round trip


def test_backup_and_restore_round_trip(
    client: TestClient, settings: Settings, populated: dict[str, Any]
) -> None:
    name = make_backup(client)
    listing = client.get(f"{API}/backups").json()
    (info,) = listing["items"]
    assert (info["name"], info["documents"], info["includes_conversations"]) == (name, 2, True)
    assert info["error_code"] is None and info["schema_version"] == 5
    verified = client.post(f"{API}/backups/{name}/verify").json()
    assert verified["valid"] is True and verified["files"] == 3  # database and two documents

    # Change everything after the backup.
    client.delete(f"{API}/documents/{populated['terminal']}")
    client.patch(f"{API}/documents/{populated['vacation']}", json={"filename": "renamed.md"})
    client.delete(f"{API}/collections/{populated['hr']}")
    client.delete(f"{API}/conversations/{populated['conversation']}")
    newer = upload(client, "newer.md", b"# Newer\n\nAdded after the backup.\n")
    until(lambda: document(client, newer)["status"] == "processed")

    refused = client.post(f"{API}/backups/{name}/restore", json={"confirm": False})
    assert refused.status_code == 422
    started = client.post(f"{API}/backups/{name}/restore", json={"confirm": True})
    assert started.status_code == 202 and started.json()["kind"] == "restore"
    status = wait_operation(client)
    assert status["state"] == "succeeded", status

    documents = {d["id"]: d for d in client.get(f"{API}/documents").json()["items"]}
    assert set(documents) == {populated["terminal"], populated["vacation"]}
    vacation = documents[populated["vacation"]]
    assert (vacation["filename"], vacation["enabled"], vacation["collection_ids"]) == (
        "vacation.md",
        False,
        [populated["hr"]],
    )
    assert client.get(f"{API}/documents/{populated['terminal']}/file").content == TERMINAL
    assert not (settings.resolved_documents_dir() / newer).exists()
    assistant = client.get(f"{API}/assistants/{populated['assistant']}").json()
    assert assistant["collection_ids"] == [populated["hr"]]
    assert client.get(f"{API}/conversations/{populated['conversation']}").status_code == 200
    # Search works on the restored indexes without re-indexing.
    result = client.post(f"{API}/knowledge/search", json={"query": "E-502"}).json()
    assert result["results"][0]["document_id"] == populated["terminal"]
    # The data from before the restore was saved automatically.
    names = [b["name"] for b in client.get(f"{API}/backups").json()["items"]]
    assert any(n.startswith("before-restore-") for n in names)
    # Background processing runs again after the restore.
    again = upload(client, "after.md", b"# After\n\nProcessed after restoring.\n")
    until(lambda: indexed(client, again))
    leftovers = [p.name for p in settings.resolved_data_dir().iterdir() if p.name.startswith(".")]
    assert leftovers == [] and not (settings.resolved_data_dir() / swap.STATE_FILE).exists()


def test_backup_without_conversations(client: TestClient, populated: dict[str, Any]) -> None:
    name = make_backup(client, conversations=False)
    assert name.endswith("-no-conversations.zip")
    assert client.get(f"{API}/backups").json()["items"][0]["includes_conversations"] is False
    client.post(f"{API}/backups/{name}/restore", json={"confirm": True})
    assert wait_operation(client)["state"] == "succeeded"
    assert client.get(f"{API}/conversations").json()["total"] == 0
    assert client.get(f"{API}/documents").json()["total"] == 2


def test_download_upload_and_delete(client: TestClient, populated: dict[str, Any]) -> None:
    name = make_backup(client)
    downloaded = client.get(f"{API}/backups/{name}/download")
    assert downloaded.headers["content-type"] == "application/zip"
    uploaded = client.post(
        f"{API}/backups/upload",
        content=downloaded.content,
        headers={"content-type": "application/zip"},
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["name"].startswith("uploaded-")
    assert uploaded.json()["documents"] == 2
    for bad, code in [(b"not a zip", "backup_invalid"), (_zip({"x.txt": b"1"}), "backup_invalid")]:
        response = client.post(f"{API}/backups/upload", content=bad)
        assert (response.status_code, response.json()["error"]["code"]) == (422, code)
    assert client.delete(f"{API}/backups/{name}").status_code == 204
    assert client.get(f"{API}/backups/{name}/download").status_code == 404
    assert client.get(f"{API}/backups/..%2Fsecret.zip/download").status_code in (404, 422)


def test_file_changes_wait_for_a_running_backup(client: TestClient) -> None:
    backups = client.app.state.backups  # type: ignore[attr-defined]
    backups._copying_files = True
    try:
        response = client.post(
            f"{API}/documents", files={"file": ("a.md", TERMINAL, "text/markdown")}
        )
        assert (response.status_code, response.json()["error"]["code"]) == (
            409,
            "backup_in_progress",
        )
    finally:
        backups._copying_files = False


def test_maintenance_mode_refuses_requests(client: TestClient) -> None:
    maintenance = client.app.state.backups.maintenance  # type: ignore[attr-defined]
    maintenance.active = True
    try:
        refused = client.get(f"{API}/documents")
        assert (refused.status_code, refused.json()["error"]["code"]) == (503, "maintenance")
        assert client.get(f"{API}/backups/status").status_code == 200
        assert client.get(f"{API}/health").status_code == 200
    finally:
        maintenance.active = False
    assert client.get(f"{API}/documents").status_code == 200


# Failures leave the data in place


def test_failed_swap_rolls_back(
    client: TestClient, populated: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    name = make_backup(client)
    newer = upload(client, "newer.md", b"# Newer\n\nKept when the restore fails.\n")
    until(lambda: document(client, newer)["status"] == "processed")

    real_replace = os.replace

    def failing_replace(source: Any, target: Any) -> None:
        if ".documents-restore-" in str(source) or "documents-restore-" in str(source):
            raise OSError("disk unplugged")
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", failing_replace)
    client.post(f"{API}/backups/{name}/restore", json={"confirm": True})
    status = wait_operation(client)
    assert status["state"] == "failed" and status["error_code"] == "backup_failed"
    monkeypatch.undo()
    # Everything as before the attempt, and the application keeps working.
    assert document(client, newer)["status"] == "processed"
    assert client.get(f"{API}/documents/{newer}/file").status_code == 200
    again = upload(client, "after.md", b"# After\n\nStill processing.\n")
    until(lambda: indexed(client, again))


def test_restore_refuses_damaged_or_newer_backups(
    client: TestClient, settings: Settings, populated: dict[str, Any]
) -> None:
    name = make_backup(client)
    path = settings.resolved_data_dir() / "backups" / name
    damaged = settings.resolved_data_dir() / "backups" / "damaged.zip"
    _rewrite(
        path,
        damaged,
        lambda n, data: data.replace(b"E-502", b"E-999") if n.startswith("documents/") else data,
    )
    client.post(f"{API}/backups/damaged.zip/restore", json={"confirm": True})
    status = wait_operation(client)
    assert (status["state"], status["error_code"]) == ("failed", "backup_corrupted")

    newer = settings.resolved_data_dir() / "backups" / "newer.zip"
    _rewrite(path, newer, manifest=lambda m: {**m, "schema_version": 999})
    info = next(b for b in client.get(f"{API}/backups").json()["items"] if b["name"] == "newer.zip")
    assert info["error_code"] == "backup_too_new"
    client.post(f"{API}/backups/newer.zip/restore", json={"confirm": True})
    assert wait_operation(client)["error_code"] == "backup_too_new"
    assert client.get(f"{API}/documents").json()["total"] == 2  # nothing changed


def test_interrupted_restore_is_rolled_back_at_startup(tmp_path: Path) -> None:
    data, docs = tmp_path / "data", tmp_path / "data" / "documents"
    docs.mkdir(parents=True)
    live = data / "localmind.db"
    live.write_text("previous database")
    (docs / "file").write_text("previous document")
    p = swap.plan(data, live, docs, "t0")
    Path(p.staged_db).parent.mkdir()
    Path(p.staged_db).write_text("restored database")
    Path(p.staged_docs).mkdir()
    # Simulate a crash after the live data was moved aside and the database replaced.
    (data / swap.STATE_FILE).write_text(json.dumps(asdict(p)))
    Path(p.previous_dir).mkdir()
    os.replace(live, Path(p.previous_dir) / live.name)
    os.replace(docs, p.previous_docs)
    os.replace(p.staged_db, live)

    assert swap.recover_interrupted_restore(data) is True
    assert live.read_text() == "previous database"
    assert (docs / "file").read_text() == "previous document"
    assert sorted(x.name for x in data.iterdir()) == ["documents", "localmind.db"]
    assert swap.recover_interrupted_restore(data) is False


# Archive validation (untrusted input)


def _zip(members: dict[str, bytes], *, symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            if name == symlink:
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def _rewrite(
    source: Path,
    target: Path,
    change: Any = None,
    manifest: Any = None,
    extra: dict[str, bytes] | None = None,
) -> None:
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
        for info in old.infolist():
            data = old.read(info.filename)
            if info.filename == "manifest.json" and manifest:
                data = json.dumps(manifest(json.loads(data))).encode()
            elif change:
                data = change(info.filename, data)
            new.writestr(info.filename, data)
        for name, data in (extra or {}).items():
            new.writestr(name, data)


@pytest.fixture
def valid_backup(client: TestClient, settings: Settings, populated: dict[str, Any]) -> Path:
    return settings.resolved_data_dir() / "backups" / make_backup(client)


@pytest.mark.parametrize(
    "name",
    [
        "../evil.txt",
        "/etc/passwd",
        "documents/..\\..\\evil.md",
        "documents/" + "a" * 32 + "/../../evil.md",
        "documents/" + "a" * 32 + "/payload.exe",
        "database/other.db",
        "C:/Windows/evil.md",
    ],
)
def test_unexpected_member_names_are_rejected(
    valid_backup: Path, tmp_path: Path, name: str
) -> None:
    target = tmp_path / "bad.zip"
    _rewrite(valid_backup, target, extra={name: b"x"})
    with pytest.raises(ArchiveError) as error:
        read_manifest(target)
    assert error.value.code == "backup_invalid"


def test_links_and_missing_parts_are_rejected(valid_backup: Path, tmp_path: Path) -> None:
    link = tmp_path / "link.zip"
    member = "documents/" + "b" * 32 + "/original.md"
    link.write_bytes(
        _zip(
            {"manifest.json": b"{}", "database/localmind.db": b"", member: b"/etc"}, symlink=member
        )
    )
    with pytest.raises(ArchiveError, match="links"):
        read_manifest(link)
    for members in ({"database/localmind.db": b""}, {"manifest.json": b"{}"}):
        partial = tmp_path / "partial.zip"
        partial.write_bytes(_zip(members))
        with pytest.raises(ArchiveError):
            read_manifest(partial)
    unlisted = tmp_path / "unlisted.zip"
    _rewrite(valid_backup, unlisted, extra={"documents/" + "c" * 32 + "/original.md": b"x"})
    with pytest.raises(ArchiveError, match="do not match"):
        read_manifest(unlisted)


def test_tampered_content_fails_verification(valid_backup: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "tampered.zip"
    _rewrite(valid_backup, tampered, lambda n, d: d.replace(b"team lead", b"team XXXX"))
    read_manifest(tampered)  # the structure is fine...
    with pytest.raises(ArchiveError) as error:  # ...but the checksum is not
        verify_archive(tampered, max_schema_version=5)
    assert error.value.code == "backup_corrupted"


def test_extraction_never_overwrites(valid_backup: Path, tmp_path: Path) -> None:
    manifest = verify_archive(valid_backup, max_schema_version=5)
    database, documents = tmp_path / "x.db", tmp_path / "docs"
    documents.mkdir()
    extract_archive(valid_backup, manifest, database, documents)
    files = sorted(p.relative_to(documents).as_posix() for p in documents.rglob("*") if p.is_file())
    assert len(files) == 2 and all(f.endswith("/original.md") for f in files)
    with pytest.raises(FileExistsError):
        extract_archive(valid_backup, manifest, database, tmp_path / "other")


def test_administration_works_without_network(
    client: TestClient, populated: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every administration feature runs with all network access refused (offline use)."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)

    assert client.get(f"{API}/admin/overview").status_code == 200
    assert client.post(f"{API}/system/checks").json()["database"]["integrity"] == ["ok"]
    for action in ("rebuild_keyword_index", "rebuild_vector_index", "compact_database"):
        assert client.post(f"{API}/system/repair", json={"action": action}).status_code == 200
    assert client.post(f"{API}/jobs/pause").json()["paused"] is True
    assert client.post(f"{API}/jobs/resume").json()["paused"] is False
    collection = create_collection(client, "Offline")
    bulk = client.post(
        f"{API}/documents/bulk",
        json={"action": "add_to_collection", "filter": {}, "collection_id": collection},
    )
    assert bulk.json()["succeeded"] == 2
    name = make_backup(client)
    assert client.post(f"{API}/backups/{name}/verify").status_code == 200
    client.post(f"{API}/backups/{name}/restore", json={"confirm": True})
    assert wait_operation(client)["state"] == "succeeded"
