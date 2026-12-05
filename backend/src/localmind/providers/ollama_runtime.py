"""Ollama as LocalMind's runtime (ADR 0003, ADR 0010).

At startup (installed app only) LocalMind looks for a running Ollama at the configured address
and uses it if found, together with the models it already has. Otherwise it runs its own
private instance on 127.0.0.1:`private_port`: an installed Ollama binary if there is one, else
a pinned official build downloaded during setup and verified by SHA-256. The private
instance is restarted if it exits unexpectedly and stopped when LocalMind stops; an Ollama
that LocalMind did not start is never stopped.
"""

import asyncio
import hashlib
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

import httpx

from localmind.providers.runtime import RuntimeState, RuntimeStatus

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RuntimeDownload:
    """A pinned runtime build: the only one LocalMind installs, verified before use."""

    version: str
    url: str
    sha256: str
    size: int
    platform: str  # sys.platform value it runs on
    machines: tuple[str, ...]  # platform.machine() values


# Official build from https://github.com/ollama/ollama/releases (checksum cross-checked with
# the release's sha256sum.txt on 2026-12-04). Includes NVIDIA GPU support.
OLLAMA_WINDOWS = RuntimeDownload(
    version="0.40.19",
    url="https://github.com/ollama/ollama/releases/download/v0.40.19/ollama-windows-amd64.zip",
    sha256="0114b9f103d783b96f14390cf7f11d0fa360040b3ee9941f370fdee503cca308",
    size=1_718_318_809,
    platform="win32",
    machines=("AMD64", "x86_64"),
)

_EXE = "ollama.exe" if sys.platform == "win32" else "ollama"
_CREATE_NO_WINDOW = 0x08000000
_HEALTH_TIMEOUT_SECONDS = 60.0
# Restarts allowed within the window before the runtime is reported as failed.
_MAX_RESTARTS = 5
_RESTART_WINDOW_SECONDS = 600.0
_LOG_MAX_BYTES = 5 * 1024 * 1024
_CHUNK = 1024 * 1024


class OllamaRuntime:
    def __init__(
        self,
        data_dir: Path,
        configured_url: str,
        private_port: int,
        *,
        managed: bool,
        download: RuntimeDownload = OLLAMA_WINDOWS,
        system_binaries: list[Path] | None = None,
    ) -> None:
        self.data_dir = data_dir
        self.download = download
        self.runtime_dir = data_dir / "runtime" / "ollama"
        self._process: subprocess.Popen[bytes] | None = None
        self._supervisor: asyncio.Task[None] | None = None
        self._installer: asyncio.Task[None] | None = None
        self._restarts: list[float] = []
        self._binary: Path | None = None
        if not managed:
            self._status = RuntimeStatus("unmanaged", configured_url, private=False)
            return
        version = _probe_version(configured_url)
        if version is not None:
            logger.info("Using the running Ollama %s at %s", version, configured_url)
            self._status = RuntimeStatus("external", configured_url, private=False, version=version)
            return
        self._binary = _find_binary(
            self.runtime_dir, system_binaries if system_binaries is not None else _system_binaries()
        )
        private_url = f"http://127.0.0.1:{private_port}"
        state: RuntimeState = (
            "stopped"
            if self._binary
            else "not_installed"
            if self._can_download()
            else "unsupported"
        )
        self._status = RuntimeStatus(state, private_url, private=True)

    @property
    def base_url(self) -> str:
        return self._status.base_url

    def status(self) -> RuntimeStatus:
        return self._status

    async def start(self) -> None:
        if not self._status.private or self._binary is None or self._supervisor is not None:
            return
        self._supervisor = asyncio.create_task(self._supervise(), name="ollama-runtime")

    async def stop(self) -> None:
        for task in (self._installer, self._supervisor):
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self._installer = self._supervisor = None
        await asyncio.to_thread(self._terminate)
        if self._status.private and self._status.state in ("running", "starting"):
            self._set("stopped")

    def install(self) -> bool:
        if not self._status.private or self._binary is not None or not self._can_download():
            return False
        if self._installer is not None and not self._installer.done():
            return False
        self._installer = asyncio.create_task(self._install(), name="ollama-install")
        return True

    async def cancel_install(self) -> None:
        if self._installer is not None and not self._installer.done():
            self._installer.cancel()
            await asyncio.gather(self._installer, return_exceptions=True)
            self._set("not_installed", error_code="install_cancelled")

    # Installing

    def _can_download(self) -> bool:
        return (
            sys.platform == self.download.platform and platform.machine() in self.download.machines
        )

    async def _install(self) -> None:
        archive = self.data_dir / "runtime" / f"ollama-{self.download.version}.zip"
        try:
            self._set("downloading", download_bytes=0, download_total=self.download.size)
            await self._fetch(archive)
            self._set("installing")
            await asyncio.to_thread(self._unpack, archive)
            archive.unlink(missing_ok=True)
            self._binary = _find_binary(self.runtime_dir, [])
            if self._binary is None:
                raise RuntimeError("the archive did not contain the runtime")
            logger.info("Installed Ollama %s", self.download.version)
            self._set("stopped")
            await self.start()
        except asyncio.CancelledError:
            raise
        except _ChecksumError:
            archive.unlink(missing_ok=True)
            self._set(
                "not_installed",
                error_code="runtime_checksum_mismatch",
                error_message="The downloaded AI runtime failed verification and was deleted.",
            )
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("Runtime download failed: %s", type(exc).__name__)
            self._set(
                "not_installed",
                error_code="runtime_download_failed",
                error_message="The AI runtime could not be downloaded. Check the internet "
                "connection and try again; the download continues where it stopped.",
            )
        except Exception:
            logger.exception("Runtime installation failed")
            self._set(
                "not_installed",
                error_code="runtime_install_failed",
                error_message="The AI runtime could not be installed.",
            )

    async def _fetch(self, archive: Path) -> None:
        """Download (resuming a partial file) and verify the pinned archive."""
        partial = archive.with_suffix(".part")

        def prepare() -> tuple[bool, int]:
            archive.parent.mkdir(parents=True, exist_ok=True)
            complete = archive.exists() and _sha256(archive) == self.download.sha256
            return complete, partial.stat().st_size if partial.exists() else 0

        complete, offset = await asyncio.to_thread(prepare)
        if complete:
            return
        if offset > self.download.size:
            partial.unlink()
            offset = 0
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        async with (
            httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(60.0)) as client,
            client.stream("GET", self.download.url, headers=headers) as response,
        ):
            if response.status_code == 200:
                offset = 0  # the server ignored the range: start over
            elif response.status_code != 206:
                response.raise_for_status()
            with partial.open("ab" if offset else "wb") as out:
                done = offset
                # As received, so an interrupted download keeps everything that arrived.
                async for chunk in response.aiter_bytes():
                    await asyncio.to_thread(out.write, chunk)
                    done += len(chunk)
                    if done > self.download.size:
                        raise _ChecksumError
                    self._status = replace(self._status, download_bytes=done)
        if await asyncio.to_thread(_sha256, partial) != self.download.sha256:
            partial.unlink(missing_ok=True)
            raise _ChecksumError
        os.replace(partial, archive)

    def _unpack(self, archive: Path) -> None:
        """Extract into a fresh folder, refusing unsafe member names, then move into place."""
        staging = self.runtime_dir.with_name("ollama.staging")
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                target = _safe_member(staging, info.filename)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out, _CHUNK)
                mode = (info.external_attr >> 16) & 0o777
                if mode and sys.platform != "win32":
                    target.chmod(mode & 0o755)  # keeps the binary executable
        shutil.rmtree(self.runtime_dir, ignore_errors=True)
        os.replace(staging, self.runtime_dir)

    # Running

    async def _supervise(self) -> None:
        try:
            while True:
                if await asyncio.to_thread(_probe_version, self.base_url) is not None:
                    # Already answering (e.g. left from an earlier run): use it, do not own it.
                    self._set("running")
                    await asyncio.sleep(10)
                    continue
                if not self._allow_restart():
                    self._set(
                        "failed",
                        error_code="runtime_failed",
                        error_message="The AI runtime keeps stopping. See the log for details.",
                    )
                    return
                self._set("starting")
                try:
                    await asyncio.to_thread(self._spawn)
                except OSError as exc:
                    logger.error("Cannot start the AI runtime: %s", type(exc).__name__)
                    self._set(
                        "failed",
                        error_code="runtime_start_failed",
                        error_message="The AI runtime could not be started.",
                    )
                    await asyncio.sleep(min(2 ** len(self._restarts), 30))
                    continue
                version = await self._wait_ready()
                if version is not None:
                    self._set("running", version=version)
                    logger.info("Private Ollama %s running at %s", version, self.base_url)
                code = await asyncio.to_thread(self._wait_exit)
                logger.warning("Private Ollama exited with code %s", code)
                await asyncio.sleep(min(2 ** len(self._restarts), 30))
        except asyncio.CancelledError:
            raise

    def _allow_restart(self) -> bool:
        now = time.monotonic()
        self._restarts = [t for t in self._restarts if now - t < _RESTART_WINDOW_SECONDS]
        self._restarts.append(now)
        return len(self._restarts) <= _MAX_RESTARTS

    def _spawn(self) -> None:
        assert self._binary is not None
        port = self.base_url.rsplit(":", 1)[1]
        env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}"}
        log = self.data_dir / "logs" / "ollama.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > _LOG_MAX_BYTES:
            log.unlink()
        with log.open("ab") as out:
            # The binary is LocalMind's verified download or the user's installed Ollama.
            self._process = subprocess.Popen(  # noqa: S603
                [str(self._binary), "serve"],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                start_new_session=sys.platform != "win32",
            )

    async def _wait_ready(self) -> str | None:
        deadline = time.monotonic() + _HEALTH_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                return None
            version = await asyncio.to_thread(_probe_version, self.base_url)
            if version is not None:
                return version
            await asyncio.sleep(0.5)
        return None

    def _wait_exit(self) -> int | None:
        return self._process.wait() if self._process is not None else None

    def _terminate(self) -> None:
        process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        logger.info("Private Ollama stopped")

    def _set(self, state: RuntimeState, **changes: object) -> None:
        fields = {"error_code": None, "error_message": None, **changes}
        self._status = replace(self._status, state=state, **fields)  # type: ignore[arg-type]


class _ChecksumError(Exception):
    pass


def _probe_version(base_url: str) -> str | None:
    try:
        response = httpx.get(f"{base_url}/api/version", timeout=1.5)
        if response.status_code == 200:
            return str(response.json().get("version", ""))
    except (httpx.HTTPError, ValueError):
        pass
    return None


def _system_binaries() -> list[Path]:
    """Where an Ollama installed by the user lives, so its models are reused."""
    found: list[Path] = []
    on_path = shutil.which("ollama")
    if on_path:
        found.append(Path(on_path))
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local:
        found.append(Path(local) / "Programs" / "Ollama" / "ollama.exe")
    return found


def _find_binary(runtime_dir: Path, system: list[Path]) -> Path | None:
    for candidate in [*system, runtime_dir / _EXE]:
        if candidate.is_file():
            return candidate
    return None


def _safe_member(root: Path, name: str) -> Path:
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or ":" in name:
        raise ValueError(f"unsafe archive member: {name!r}")
    target = (root / Path(*path.parts)).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError(f"unsafe archive member: {name!r}")
    return target


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while data := source.read(_CHUNK):
            digest.update(data)
    return digest.hexdigest()
