"""Computer resources for the health page. Every figure is optional: psutil does not support
every value on every platform, and a missing figure must never break the page."""

import logging
import platform
import shutil
from dataclasses import dataclass
from pathlib import Path

import psutil

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Resources:
    cpu_percent: float | None
    cpu_count: int | None
    memory_total_bytes: int | None
    memory_available_bytes: int | None
    disk_total_bytes: int | None
    disk_free_bytes: int | None
    platform: str


def resources(data_dir: Path) -> Resources:
    """Blocking (samples CPU use for 0.2 s); call from a worker thread."""
    cpu_percent = cpu_count = memory_total = memory_available = None
    disk_total = disk_free = None
    try:
        cpu_percent = float(psutil.cpu_percent(interval=0.2))
        cpu_count = psutil.cpu_count(logical=True)
    except Exception as exc:
        logger.debug("CPU figures unavailable: %s", type(exc).__name__)
    try:
        memory = psutil.virtual_memory()
        memory_total, memory_available = int(memory.total), int(memory.available)
    except Exception as exc:
        logger.debug("Memory figures unavailable: %s", type(exc).__name__)
    try:
        usage = shutil.disk_usage(_existing(data_dir))
        disk_total, disk_free = usage.total, usage.free
    except OSError as exc:
        logger.debug("Disk figures unavailable: %s", type(exc).__name__)
    return Resources(
        cpu_percent=cpu_percent,
        cpu_count=cpu_count,
        memory_total_bytes=memory_total,
        memory_available_bytes=memory_available,
        disk_total_bytes=disk_total,
        disk_free_bytes=disk_free,
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
    )


def disk_free(path: Path) -> int | None:
    try:
        return shutil.disk_usage(_existing(path)).free
    except OSError:
        return None


def _existing(path: Path) -> Path:
    while not path.exists() and path.parent != path:
        path = path.parent
    return path
