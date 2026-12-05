"""The installed app's entry point (LocalMind.exe).

    LocalMind.exe                start LocalMind, or open the running one, in the browser
    LocalMind.exe --background   start without opening the browser (start with Windows)
    LocalMind.exe --stop         ask the running LocalMind to quit
    LocalMind.exe --serve        internal: the server process started by the launcher

The launcher holds the single-instance lock, picks a free local port, runs the server as a
child process and restarts it if it crashes (not when it quits on request), and opens the
browser once the server answers. The server itself finds or starts the AI runtime.
"""

import argparse
import logging
import multiprocessing
import os
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path
from types import FrameType

from localmind import __version__
from localmind.core.config import Settings, get_settings
from localmind.core.logging import configure_logging
from localmind.desktop.instance import (
    InstanceInfo,
    InstanceLock,
    clear_instance,
    find_free_port,
    read_instance,
    write_instance,
)
from localmind.desktop.processes import bind_children_to_this_process
from localmind.desktop.update_recovery import roll_back_failed_update, update_started

logger = logging.getLogger("localmind.launcher")

HOST = "127.0.0.1"
_READY_TIMEOUT_SECONDS = 90.0
# Server crashes tolerated within the window before the launcher gives up.
_MAX_CRASHES = 3
_CRASH_WINDOW_SECONDS = 300.0
_EXIT_REQUESTED = 0


def main(argv: list[str] | None = None) -> int:
    # Document processing starts child processes; inside the frozen app they re-enter here.
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(prog="LocalMind")
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args(argv)
    settings = get_settings()
    data_dir = settings.resolved_data_dir()
    if args.serve:
        return serve(settings)
    configure_logging(settings.log_level, settings.log_file or data_dir / "logs" / "launcher.log")
    if args.stop:
        return 0 if request_stop(data_dir) else 1
    return launch(settings, data_dir, open_browser=not args.background)


def serve(settings: Settings) -> int:
    """Run the server in this process (the launcher's child)."""
    from localmind.__main__ import run_server

    return run_server(settings)


def launch(settings: Settings, data_dir: Path, *, open_browser: bool) -> int:
    if settings.host != HOST:
        # No accounts yet: the installed app never listens beyond this computer (Phase 7).
        logger.error("Refusing to listen on %s; LocalMind is localhost-only", settings.host)
        return 2
    lock = InstanceLock(data_dir)
    if not lock.acquire():
        running = read_instance(data_dir)
        logger.info("LocalMind is already running; opening it")
        if running and open_browser:
            webbrowser.open(running.url)
        return 0
    try:
        port = find_free_port(HOST, settings.port)
        if port is None:
            logger.error("No free port from %d", settings.port)
            return 3
        if port != settings.port:
            logger.info("Port %d is in use; using %d", settings.port, port)
        bind_children_to_this_process()
        return _supervise(settings, data_dir, port, open_browser=open_browser)
    finally:
        clear_instance(data_dir)
        lock.release()


def _supervise(settings: Settings, data_dir: Path, port: int, *, open_browser: bool) -> int:
    url = f"http://{HOST}:{port}"
    env = {
        **os.environ,
        "LOCALMIND_PORT": str(port),
        "LOCALMIND_MANAGED_RUNTIME": "true",
        "LOCALMIND_LOG_FILE": str(settings.log_file or data_dir / "logs" / "localmind.log"),
    }
    crashes: list[float] = []
    stopping = False
    child: subprocess.Popen[bytes] | None = None

    def stop(signum: int, frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            _ask_shutdown(url)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    try:
        while not stopping:
            child = _start_server(env)
            # Published at once, so a second launch finds the address while this one starts.
            write_instance(data_dir, InstanceInfo(pid=os.getpid(), port=port, url=url))
            if _wait_ready(url, child):
                update_started(data_dir, __version__)
                if open_browser:
                    webbrowser.open(url)
                    open_browser = False
                code = child.wait()
            else:
                # Never answered: as broken as a crash.
                logger.error("The server did not start answering")
                if child.poll() is None:
                    child.terminate()
                code = child.wait()
                code = code if code != _EXIT_REQUESTED else 1
            if stopping or code == _EXIT_REQUESTED:
                logger.info("LocalMind stopped")
                return 0
            now = time.monotonic()
            crashes = [t for t in crashes if now - t < _CRASH_WINDOW_SECONDS] + [now]
            logger.error("The server exited unexpectedly (code %s)", code)
            if len(crashes) > _MAX_CRASHES:
                logger.error("Giving up after %d crashes; see localmind.log", len(crashes))
                roll_back_failed_update(
                    data_dir,
                    data_dir / "localmind.db",
                    settings.resolved_documents_dir(),
                    __version__,
                )
                return 1
            time.sleep(2)
        return 0
    finally:
        if child is not None and child.poll() is None:
            # Ask first (finishes requests, stops the private runtime), then insist.
            _ask_shutdown(url)
            try:
                child.wait(20)
            except subprocess.TimeoutExpired:
                child.terminate()
                try:
                    child.wait(10)
                except subprocess.TimeoutExpired:
                    child.kill()


def _start_server(env: dict[str, str]) -> subprocess.Popen[bytes]:
    command = [sys.executable, "--serve"] if getattr(sys, "frozen", False) else [
        sys.executable, "-m", "localmind.desktop.launcher", "--serve",
    ]  # fmt: skip
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    # Runs this same program in server mode.
    return subprocess.Popen(command, env=env, creationflags=flags)  # noqa: S603


def _wait_ready(url: str, child: subprocess.Popen[bytes]) -> bool:
    deadline = time.monotonic() + _READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline and child.poll() is None:
        if _healthy(url):
            return True
        time.sleep(0.3)
    return False


def _healthy(url: str) -> bool:
    try:
        # Fixed local address of the server this launcher started.
        with urllib.request.urlopen(f"{url}/api/v1/health", timeout=2) as response:  # noqa: S310
            return bool(response.status == 200)
    except OSError:
        return False


def _ask_shutdown(url: str) -> bool:
    # Fixed local address of the server this launcher started.
    request = urllib.request.Request(f"{url}/api/v1/system/shutdown", method="POST")  # noqa: S310
    try:
        urllib.request.urlopen(request, timeout=5).close()  # noqa: S310 - local address
    except OSError:
        return False
    return True


def request_stop(data_dir: Path) -> bool:
    """Ask the running LocalMind to quit (used by the "Stop LocalMind" shortcut and the
    installer before replacing files)."""
    running = read_instance(data_dir)
    if running is None:
        return True
    if not _ask_shutdown(running.url):
        return read_instance(data_dir) is None
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if read_instance(data_dir) is None:
            return True
        time.sleep(0.3)
    return False


if __name__ == "__main__":
    sys.exit(main())
