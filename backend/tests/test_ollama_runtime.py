"""Phase 7 AI runtime management: detection, private instance, supervision, install."""

import asyncio
import hashlib
import io
import os
import platform
import signal
import sys
import threading
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from localmind.providers.ollama_runtime import OllamaRuntime, RuntimeDownload, _safe_member
from tests.runtime_helpers import (
    FAKE_OLLAMA,
    fake_ollama_server,
    free_port,
    process_alive,
    write_fake_ollama,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX fake runtime")


async def until(condition: object, seconds: float = 30) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < deadline:
        if condition():  # type: ignore[operator]
            return
        await asyncio.sleep(0.1)
    raise AssertionError("condition not reached")


def test_development_mode_is_unmanaged(tmp_path: Path) -> None:
    runtime = OllamaRuntime(tmp_path, "http://127.0.0.1:1", 11435, managed=False)
    assert (runtime.status().state, runtime.base_url) == ("unmanaged", "http://127.0.0.1:1")
    assert not runtime.install()


async def test_a_running_ollama_is_used_and_never_stopped(tmp_path: Path) -> None:
    with fake_ollama_server() as url:
        runtime = OllamaRuntime(tmp_path, url, free_port(), managed=True, system_binaries=[])
        status = runtime.status()
        assert (status.state, status.private, status.version) == ("external", False, "9.9.9")
        assert runtime.base_url == url
        await runtime.start()
        await runtime.stop()
        assert runtime.status().state == "external"


async def test_private_runtime_is_started_restarted_and_stopped(tmp_path: Path) -> None:
    binary = write_fake_ollama(tmp_path / "bin")
    port = free_port()
    runtime = OllamaRuntime(
        tmp_path / "data", "http://127.0.0.1:1", port, managed=True, system_binaries=[binary]
    )
    assert runtime.status().state == "stopped" and runtime.base_url.endswith(f":{port}")
    await runtime.start()
    try:
        await until(lambda: runtime.status().state == "running")
        first = runtime._process
        assert first is not None
        os.kill(first.pid, signal.SIGKILL)  # an unexpected crash
        await until(lambda: runtime._process not in (None, first))
        await until(lambda: runtime.status().state == "running")
        second = runtime._process
        assert second is not None
    finally:
        await runtime.stop()
    assert runtime.status().state == "stopped"
    assert not process_alive(second.pid) or second.poll() is not None


def test_nothing_installed(tmp_path: Path) -> None:
    runtime = OllamaRuntime(
        tmp_path, "http://127.0.0.1:1", free_port(), managed=True, system_binaries=[]
    )
    # No pinned build for this test machine: the user is asked to install Ollama.
    assert runtime.status().state in ("unsupported", "not_installed")


def _archive(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o755 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


@contextmanager
def download_server(data: bytes, drop_after: int | None = None) -> Iterator[tuple[str, list[str]]]:
    """Serves `data`, honouring Range; the first full response stops after `drop_after`."""
    ranges: list[str] = []
    dropped = [False]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            start = 0
            header = self.headers.get("Range")
            if header:
                ranges.append(header)
                start = int(header.split("=")[1].split("-")[0])
                self.send_response(206)
            else:
                self.send_response(200)
            body = data[start:]
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if drop_after is not None and not dropped[0] and not header:
                dropped[0] = True
                self.wfile.write(body[:drop_after])
                self.wfile.flush()
                self.connection.shutdown(2)
                return
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/ollama.zip", ranges
    finally:
        server.shutdown()
        server.server_close()


def _pinned(url: str, data: bytes, sha256: str | None = None) -> RuntimeDownload:
    return RuntimeDownload(
        version="test",
        url=url,
        sha256=sha256 or hashlib.sha256(data).hexdigest(),
        size=len(data),
        platform=sys.platform,
        machines=(platform.machine(),),
    )


async def test_install_downloads_resumes_verifies_and_starts(tmp_path: Path) -> None:
    payload = FAKE_OLLAMA.format(python=sys.executable).encode() + b"#" * 300_000
    data = _archive({"ollama": payload, "lib/readme.txt": b"x"})
    with download_server(data, drop_after=100_000) as (url, ranges):
        runtime = OllamaRuntime(
            tmp_path, "http://127.0.0.1:1", free_port(), managed=True,
            download=_pinned(url, data), system_binaries=[],
        )  # fmt: skip
        assert runtime.status().state == "not_installed"
        assert runtime.install()
        # The connection drops part-way: the first attempt fails and keeps the part file.
        await until(lambda: runtime.status().error_code is not None)
        assert runtime.status().state == "not_installed"
        assert runtime.status().error_code == "runtime_download_failed"
        assert (tmp_path / "runtime" / "ollama-test.part").stat().st_size > 0
        assert runtime.install()
        try:
            try:
                await until(lambda: runtime.status().state == "running")
            except AssertionError:
                raise AssertionError(f"status: {runtime.status()}") from None
        finally:
            await runtime.stop()
        assert ranges and ranges[0].startswith("bytes=")  # resumed, not restarted
        assert (tmp_path / "runtime" / "ollama" / "lib" / "readme.txt").exists()
        assert not (tmp_path / "runtime" / "ollama-test.zip").exists()


async def test_checksum_mismatch_is_refused(tmp_path: Path) -> None:
    data = _archive({"ollama": b"not the real thing"})
    with download_server(data) as (url, _):
        runtime = OllamaRuntime(
            tmp_path, "http://127.0.0.1:1", free_port(), managed=True,
            download=_pinned(url, data, sha256="0" * 64), system_binaries=[],
        )  # fmt: skip
        runtime.install()
        await until(lambda: runtime.status().error_code is not None)
        assert runtime.status().error_code == "runtime_checksum_mismatch"
        assert not (tmp_path / "runtime" / "ollama").exists()
        assert not list((tmp_path / "runtime").glob("*.part"))


@pytest.mark.parametrize("name", ["../evil", "/etc/passwd", "a/../../evil", "C:/x", "..\\x"])
def test_unsafe_archive_members_are_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError):
        _safe_member(tmp_path, name)
