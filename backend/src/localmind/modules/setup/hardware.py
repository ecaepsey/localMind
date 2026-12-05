"""What this computer offers for running AI models locally (Phase 7 setup wizard).

Uses psutil (already a dependency) and tools that come with the system or the graphics driver
(`nvidia-smi`, Windows' CIM query). Every probe has a short time limit and may come back
empty; a missing figure is shown as unknown, never as an error.
"""

import json
import logging
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from localmind.modules.admin.resources import disk_free

logger = logging.getLogger(__name__)

_PROBE_TIMEOUT_SECONDS = 8


@dataclass(frozen=True, slots=True)
class Gpu:
    name: str
    # Dedicated video memory, when the system reports it.
    memory_bytes: int | None
    vendor: str  # nvidia, amd, intel, apple, other


@dataclass(frozen=True, slots=True)
class Hardware:
    os: str  # windows, macos, linux
    os_version: str
    architecture: str  # x64, arm64, other
    cpu: str
    cpu_cores: int | None
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    disk_free_bytes: int | None
    gpus: list[Gpu] = field(default_factory=list)


def detect(data_dir: Path) -> Hardware:
    """Blocking (runs small system tools); call from a worker thread."""
    machine = platform.machine().lower()
    architecture = (
        "x64" if machine in ("amd64", "x86_64") else "arm64" if machine in ("arm64", "aarch64")
        else machine or "other"
    )  # fmt: skip
    memory_total = memory_available = None
    try:
        memory = psutil.virtual_memory()
        memory_total, memory_available = int(memory.total), int(memory.available)
    except Exception as exc:
        logger.debug("Memory figures unavailable: %s", type(exc).__name__)
    return Hardware(
        os={"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux"),
        os_version=platform.release(),
        architecture=architecture,
        cpu=platform.processor() or platform.machine(),
        cpu_cores=psutil.cpu_count(logical=True),
        memory_total_bytes=memory_total,
        memory_available_bytes=memory_available,
        disk_free_bytes=disk_free(data_dir),
        gpus=_gpus(architecture),
    )


def _gpus(architecture: str) -> list[Gpu]:
    found = _nvidia()
    if not found and sys.platform == "win32":
        found = _windows_video_controllers()
    if not found and sys.platform == "darwin" and architecture == "arm64":
        # Apple silicon: the GPU shares the main memory.
        found = [Gpu("Apple GPU (shared memory)", None, "apple")]
    return found


def _nvidia() -> list[Gpu]:
    tool = shutil.which("nvidia-smi")
    if tool is None:
        return []
    output = _run([tool, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"])
    gpus = []
    for line in output.splitlines():
        name, _, memory = line.partition(",")
        try:
            megabytes = int(memory.strip())
        except ValueError:
            megabytes = 0
        if name.strip():
            gpus.append(Gpu(name.strip(), megabytes * 1024 * 1024 or None, "nvidia"))
    return gpus


def _windows_video_controllers() -> list[Gpu]:
    output = _run([
        "powershell", "-NoProfile", "-NonInteractive", "-Command",
        "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json",
    ])  # fmt: skip
    try:
        data = json.loads(output) if output.strip() else []
    except ValueError:
        return []
    gpus = []
    for item in data if isinstance(data, list) else [data]:
        name = str(item.get("Name") or "").strip()
        if not name or "basic display" in name.lower():
            continue
        memory = item.get("AdapterRAM")
        # AdapterRAM is a 32-bit field: values at its limit mean "4 GB or more".
        memory_bytes = int(memory) if isinstance(memory, int) and memory > 0 else None
        gpus.append(Gpu(name, memory_bytes, _vendor(name)))
    return gpus


def _vendor(name: str) -> str:
    lowered = name.lower()
    for vendor, marks in (
        ("nvidia", ("nvidia", "geforce", "quadro", "rtx")),
        ("amd", ("amd", "radeon")),
        ("intel", ("intel",)),
    ):
        if any(mark in lowered for mark in marks):
            return vendor
    return "other"


def _run(command: list[str]) -> str:
    try:
        # Fixed system tools with fixed arguments.
        result = subprocess.run(  # noqa: S603
            command,
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=False,
            creationflags=0x08000000 if sys.platform == "win32" else 0,  # CREATE_NO_WINDOW
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout if result.returncode == 0 else ""
