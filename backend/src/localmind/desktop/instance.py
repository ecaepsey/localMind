"""One LocalMind per user: an OS file lock, plus a small file telling a second launch where the
running instance is (so it can open the browser there instead of starting again)."""

import json
import os
import socket
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import IO

LOCK_FILE = "localmind.lock"
INSTANCE_FILE = "instance.json"


@dataclass(frozen=True, slots=True)
class InstanceInfo:
    pid: int
    port: int
    url: str


class InstanceLock:
    """Held for the whole life of the launcher; the OS releases it if the process dies, so a
    crash never leaves LocalMind "already running"."""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / LOCK_FILE
        self._file: IO[bytes] | None = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._file = handle
        return True

    def release(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


def write_instance(data_dir: Path, info: InstanceInfo) -> None:
    path = data_dir / INSTANCE_FILE
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(info)))
    os.replace(temporary, path)


def read_instance(data_dir: Path) -> InstanceInfo | None:
    try:
        raw = json.loads((data_dir / INSTANCE_FILE).read_text())
        return InstanceInfo(pid=int(raw["pid"]), port=int(raw["port"]), url=str(raw["url"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def clear_instance(data_dir: Path) -> None:
    (data_dir / INSTANCE_FILE).unlink(missing_ok=True)


def find_free_port(host: str, preferred: int, attempts: int = 20) -> int | None:
    """`preferred` if nothing listens there, else the next free port; None if all are taken."""
    for port in range(preferred, min(preferred + attempts, 65536)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if sys.platform != "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError:
                continue
            return port
    return None
