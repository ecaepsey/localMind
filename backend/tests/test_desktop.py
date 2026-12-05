"""Phase 7 desktop launcher: single instance, ports, start, stop, no leftover processes."""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from localmind.desktop.instance import (
    InstanceInfo,
    InstanceLock,
    clear_instance,
    find_free_port,
    read_instance,
    write_instance,
)
from tests.runtime_helpers import fake_ollama_server, free_port, process_alive

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process checks")


def test_single_instance_lock(tmp_path: Path) -> None:
    first, second = InstanceLock(tmp_path), InstanceLock(tmp_path)
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_instance_file_round_trip(tmp_path: Path) -> None:
    assert read_instance(tmp_path) is None
    write_instance(tmp_path, InstanceInfo(pid=1, port=8080, url="http://127.0.0.1:8080"))
    assert read_instance(tmp_path) == InstanceInfo(1, 8080, "http://127.0.0.1:8080")
    (tmp_path / "instance.json").write_text("{broken")
    assert read_instance(tmp_path) is None
    clear_instance(tmp_path)
    assert read_instance(tmp_path) is None


def test_busy_port_is_skipped() -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        chosen = find_free_port("127.0.0.1", port)
        assert chosen is not None and chosen != port


def _launch(data_dir: Path, port: int, ollama: str, *args: str) -> subprocess.Popen[bytes]:
    env = {
        **os.environ,
        "LOCALMIND_DATA_DIR": str(data_dir),
        "LOCALMIND_PORT": str(port),
        "LOCALMIND_OLLAMA_BASE_URL": ollama,
        "LOCALMIND_EMBEDDING_MODEL": "none",
    }
    return subprocess.Popen(
        [sys.executable, "-m", "localmind.desktop.launcher", "--background", *args],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait(condition: object, seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():  # type: ignore[operator]
            return
        time.sleep(0.2)
    raise AssertionError("condition not reached")


def _healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2) as response:
            return bool(response.status == 200)
    except OSError:
        return False


def test_launcher_runs_once_stops_cleanly_and_avoids_busy_ports(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with fake_ollama_server() as ollama, socket.socket() as busy:
        busy.bind(("127.0.0.1", free_port()))
        busy.listen()
        taken = busy.getsockname()[1]
        launcher = _launch(data, taken, ollama)
        try:
            _wait(lambda: read_instance(data) is not None)
            info = read_instance(data)
            assert info is not None and info.port != taken  # the busy port was skipped
            _wait(lambda: _healthy(info.url))
            desktop = urllib.request.urlopen(f"{info.url}/api/v1/system/desktop").read()
            assert b'"managed":true' in desktop

            # A second launch sees the running instance and exits at once.
            second = _launch(data, taken, ollama)
            assert second.wait(30) == 0
            assert launcher.poll() is None

            # "Stop LocalMind": the server quits, the launcher does not restart it.
            stop = _launch(data, taken, ollama, "--stop")
            assert stop.wait(60) == 0
            assert launcher.wait(60) == 0
            assert read_instance(data) is None
            assert not _healthy(info.url)
            assert InstanceLock(data).acquire()  # released
        finally:
            if launcher.poll() is None:
                launcher.kill()
        children = subprocess.run(
            ["pgrep", "-f", f"LOCALMIND_DATA_DIR={data}|localmind.desktop.launcher --serve"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert str(launcher.pid) not in children.stdout
        assert not process_alive(launcher.pid) or launcher.poll() is not None


def test_server_crash_is_restarted(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with fake_ollama_server() as ollama:
        launcher = _launch(data, free_port(), ollama)
        try:
            _wait(lambda: read_instance(data) is not None)
            info = read_instance(data)
            assert info is not None
            _wait(lambda: _healthy(info.url))
            server_pid = _server_pid(launcher.pid)
            assert server_pid is not None
            os.kill(server_pid, 9)  # an unexpected crash
            _wait(lambda: _server_pid(launcher.pid) not in (None, server_pid))
            _wait(lambda: _healthy(info.url))
            stop = _launch(data, free_port(), ollama, "--stop")
            assert stop.wait(60) == 0 and launcher.wait(60) == 0
        finally:
            if launcher.poll() is None:
                launcher.kill()


def _server_pid(launcher_pid: int) -> int | None:
    result = subprocess.run(
        ["pgrep", "-P", str(launcher_pid)], capture_output=True, text=True, check=False
    )
    pids = [int(p) for p in result.stdout.split()]
    return pids[0] if pids else None
