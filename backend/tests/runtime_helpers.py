"""A stand-in for the Ollama server in desktop and runtime tests: answers /api/version (and
/api/tags) on a port, like `ollama serve`, without any model."""

import json
import os
import socket
import stat
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FAKE_OLLAMA = """#!{python}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        fake = {{"version": "fake"}} if self.path == "/api/version" else {{"models": []}}
        body = json.dumps(fake)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass

if sys.argv[1:] != ["serve"]:
    sys.exit(2)
host, port = os.environ["OLLAMA_HOST"].rsplit(":", 1)
HTTPServer((host, int(port)), Handler).serve_forever()
"""


def write_fake_ollama(folder: Path) -> Path:
    """An executable `ollama` that serves like the real one (POSIX test machines)."""
    folder.mkdir(parents=True, exist_ok=True)
    binary = folder / "ollama"
    binary.write_text(FAKE_OLLAMA.format(python=sys.executable))
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    return binary


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@contextmanager
def fake_ollama_server() -> Iterator[str]:
    """A running fake Ollama; yields its base URL."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body: dict[str, object] = (
                {"version": "9.9.9"} if self.path == "/api/version" else {"models": []}
            )
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def process_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True
