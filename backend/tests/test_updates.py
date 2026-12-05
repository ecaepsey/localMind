"""Phase 7 updates: signed release information, verified downloads, success and rollback."""

import base64
import hashlib
import json
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from localmind import __version__
from localmind.core.config import Settings
from localmind.desktop import update_recovery
from localmind.main import create_app
from localmind.modules.updates.release import ReleaseError, newer, verify
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider
from tests.test_administration_api import TERMINAL, upload

API = "/api/v1"
INSTALLER = b"MZ fake installer " * 1000


def keypair() -> tuple[Ed25519PrivateKey, str]:
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return key, base64.b64encode(public).decode()


def manifest(version: str, url: str, data: bytes = INSTALLER, **changes: Any) -> bytes:
    body: dict[str, Any] = {
        "version": version,
        "released_at": "2026-12-05T10:00:00+00:00",
        "notes": {"en": "Faster search", "ru": "Быстрее поиск"},
        "installer": {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
    }
    body.update(changes)
    return json.dumps(body).encode()


def signed(key: Ed25519PrivateKey, body: bytes) -> bytes:
    return base64.b64encode(key.sign(body))


def test_signature_and_content_are_checked() -> None:
    key, public = keypair()
    body = manifest("9.0.0", "https://example.com/LocalMind-Setup-9.0.0.exe")
    release = verify(body, signed(key, body), public)
    assert (release.version, release.size, release.notes["ru"]) == (
        "9.0.0",
        len(INSTALLER),
        "Быстрее поиск",
    )

    other, _ = keypair()
    for bad_body, signature in [
        (body.replace(b"9.0.0", b"9.9.9"), signed(key, body)),  # tampered after signing
        (body, signed(other, body)),  # signed by someone else
        (body, b"not base64!"),
    ]:
        with pytest.raises(ReleaseError) as error:
            verify(bad_body, signature, public)
        assert error.value.code == "update_signature_invalid"
    insecure = manifest("9.0.0", "http://example.com/x.exe")
    with pytest.raises(ReleaseError) as error:
        verify(insecure, signed(key, insecure), public)
    assert error.value.code == "update_info_invalid"


@pytest.mark.parametrize(
    ("candidate", "current", "expected"),
    [
        ("0.2.0", "0.1.10", True),
        ("0.1.10", "0.1.9", True),
        ("0.1.0", "0.1.0", False),
        ("0.0.9", "0.1.0", False),
    ],
)
def test_version_order(candidate: str, current: str, expected: bool) -> None:
    assert newer(candidate, current) is expected


@contextmanager
def release_server(files: dict[str, bytes]) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            data = files.get(self.path)
            if data is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def updates_client(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Ed25519PrivateKey, dict[str, bytes], str]]:
    key, public = keypair()
    monkeypatch.setenv("LOCALMIND_UPDATE_PUBLIC_KEY", public)
    files: dict[str, bytes] = {}
    with release_server(files) as base:
        configured = settings.model_copy(update={"update_url": f"{base}/latest.json"})
        app = create_app(
            configured,
            provider=FakeProvider(),
            embedding_provider=FakeEmbeddingProvider(installed=["fake-embed"]),
        )
        with TestClient(app) as client:
            yield client, key, files, base


def publish(files: dict[str, bytes], key: Ed25519PrivateKey, body: bytes) -> None:
    files["/latest.json"] = body
    files["/latest.json.sig"] = signed(key, body)


def test_check_download_and_verify(updates_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, key, files, base = updates_client
    status = client.get(f"{API}/updates").json()
    assert (status["enabled"], status["current_version"], status["checked_at"]) == (
        True,
        __version__,
        None,
    )

    # Downloads must come from HTTPS URLs; the test server stands in through urlopen.
    real_urlopen = __import__("urllib.request").request.urlopen

    def local(url: str, timeout: float = 0) -> Any:
        return real_urlopen(url.replace("https://updates.test", base), timeout=timeout)

    monkeypatch.setattr("localmind.modules.updates.service.urllib.request.urlopen", local)
    files["/LocalMind-Setup-9.0.0.exe"] = INSTALLER
    publish(files, key, manifest("9.0.0", "https://updates.test/LocalMind-Setup-9.0.0.exe"))
    checked = client.post(f"{API}/updates/check").json()
    assert checked["available"] and checked["release"]["version"] == "9.0.0"
    assert checked["release"]["notes"]["en"] == "Faster search"

    client.post(f"{API}/updates/download")
    deadline = time.monotonic() + 10
    while (
        client.get(f"{API}/updates").json()["download"] == "downloading"
        and time.monotonic() < deadline
    ):
        time.sleep(0.05)
    assert client.get(f"{API}/updates").json()["download"] == "ready"
    # Installing needs the installed Windows app.
    refused = client.post(f"{API}/updates/install", json={"confirm": True})
    assert refused.json()["error"]["code"] == "update_install_unsupported"


def test_corrupted_download_is_refused(
    updates_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, key, files, base = updates_client
    real_urlopen = __import__("urllib.request").request.urlopen
    monkeypatch.setattr(
        "localmind.modules.updates.service.urllib.request.urlopen",
        lambda url, timeout=0: real_urlopen(
            url.replace("https://updates.test", base), timeout=timeout
        ),
    )
    files["/LocalMind-Setup-9.0.0.exe"] = INSTALLER[:-10] + b"tampered!!"
    publish(files, key, manifest("9.0.0", "https://updates.test/LocalMind-Setup-9.0.0.exe"))
    client.post(f"{API}/updates/check")
    client.post(f"{API}/updates/download")
    deadline = time.monotonic() + 10
    while (
        client.get(f"{API}/updates").json()["download"] == "downloading"
        and time.monotonic() < deadline
    ):
        time.sleep(0.05)
    status = client.get(f"{API}/updates").json()
    assert (status["download"], status["error_code"]) == ("failed", "update_corrupted")


def test_unsigned_or_unreachable_release(updates_client: Any) -> None:
    client, key, files, _ = updates_client
    assert client.post(f"{API}/updates/check").json()["error_code"] == "update_check_failed"
    other, _ = keypair()
    publish(files, other, manifest("9.0.0", "https://updates.test/x.exe"))
    checked = client.post(f"{API}/updates/check").json()
    assert (checked["error_code"], checked["available"]) == ("update_signature_invalid", False)
    publish(files, key, manifest("0.0.1", "https://updates.test/x.exe"))
    assert client.post(f"{API}/updates/check").json()["available"] is False  # older


def test_updates_disabled_without_a_key(client: TestClient) -> None:
    assert client.get(f"{API}/updates").json()["enabled"] is False
    assert client.post(f"{API}/updates/check").json()["error"]["code"] == "updates_disabled"


def test_successful_update_is_recorded(tmp_path: Path) -> None:
    (tmp_path / "updates").mkdir()
    (tmp_path / "updates" / "pending.json").write_text(
        json.dumps({"from_version": "0.1.0", "to_version": "0.2.0"})
    )
    update_recovery.update_started(tmp_path, "0.1.0")  # still the old version: not yet
    assert (tmp_path / "updates" / "pending.json").exists()
    update_recovery.update_started(tmp_path, "0.2.0")
    result = json.loads((tmp_path / "updates" / "last-update.json").read_text())
    assert (result["result"], result["to_version"]) == ("succeeded", "0.2.0")
    assert not (tmp_path / "updates" / "pending.json").exists()


def test_failed_update_is_rolled_back(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload(client, "terminal.md", TERMINAL)
    backups = client.app.state.backups  # type: ignore[attr-defined]
    assert client.portal is not None
    name = client.portal.call(backups.create_now, "before-update")
    data = settings.resolved_data_dir()
    installer = data / "updates" / "installers" / "LocalMind-Setup-0.1.0.exe"
    installer.parent.mkdir(parents=True)
    installer.write_bytes(b"previous version")
    (data / "updates" / "pending.json").write_text(json.dumps({
        "from_version": "0.1.0", "to_version": "0.2.0", "backup": name,
        "previous_installer": str(installer),
    }))  # fmt: skip
    # After the backup, the new version changed the data (here: deleted everything).
    for document in client.get(f"{API}/documents").json()["items"]:
        client.delete(f"{API}/documents/{document['id']}")
    client.__exit__(None, None, None)  # the app is not running when the launcher rolls back

    started: list[list[str]] = []
    monkeypatch.setattr(update_recovery, "start_detached", started.append)
    assert update_recovery.roll_back_failed_update(
        data, data / "localmind.db", settings.resolved_documents_dir(), "0.2.0"
    )
    assert started and started[0][0] == str(installer) and "/RESTART=1" in started[0]
    result = json.loads((data / "updates" / "last-update.json").read_text())
    assert result["result"] == "rolled_back"
    with TestClient(
        create_app(
            settings,
            provider=FakeProvider(),
            embedding_provider=FakeEmbeddingProvider(installed=["fake-embed"]),
        )
    ) as again:
        assert again.get(f"{API}/documents").json()["total"] == 1  # the data from before the update
        assert again.get(f"{API}/updates").json()["last_result"]["result"] == "rolled_back"
    # Nothing to undo when no update was in progress.
    assert not update_recovery.roll_back_failed_update(
        data, data / "localmind.db", settings.resolved_documents_dir(), "0.2.0"
    )
