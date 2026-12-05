"""Which chat model this computer should run (Phase 7 setup wizard).

Only models LocalMind was evaluated with are offered (Qwen3, Apache 2.0; ADR 0004). An
installed model that suits the computer is preferred over downloading another one.
"""

from collections.abc import Collection
from dataclasses import dataclass, field

from localmind.modules.setup.hardware import Hardware

GB = 1024**3
# The private AI runtime: download plus unpacked copy during installation.
RUNTIME_INSTALL_BYTES = 4 * GB
# Kept free for documents, indexes and the system.
DISK_MARGIN_BYTES = 3 * GB


@dataclass(frozen=True, slots=True)
class ModelOption:
    name: str
    # Approximate download size (Ollama library, 2026-12).
    size_bytes: int
    min_memory_bytes: int
    # "Experimental": offered, never recommended (qwen3:4b leaks its reasoning, Phase 5).
    experimental: bool = False


CATALOG = (
    ModelOption("qwen3:0.6b", 523 * 1024**2, 4 * GB),
    ModelOption("qwen3:1.7b", 1_400 * 1024**2, 8 * GB),
    ModelOption("qwen3:4b", 2_600 * 1024**2, 16 * GB, experimental=True),
)
EMBEDDING = ModelOption("bge-m3", 1_157_700_000, 4 * GB)

# Warning codes (translated by the interface).
# memory_insufficient: below the smallest model's need; memory_low: small model chosen;
# disk_low: not enough space for the downloads; architecture_unsupported: no runtime build;
# cpu_only: no graphics card found, answers are slower.


@dataclass(frozen=True, slots=True)
class Recommendation:
    chat_model: str
    options: list[ModelOption]
    installed: list[str]
    warnings: list[str] = field(default_factory=list)
    download_bytes: int = 0


def recommend(
    hardware: Hardware, installed: Collection[str], *, runtime_installed: bool
) -> Recommendation:
    memory = hardware.memory_total_bytes or 0
    present = {_short(name) for name in installed}
    warnings: list[str] = []
    fitting = [m for m in CATALOG if not m.experimental and m.min_memory_bytes <= memory]
    if not fitting:
        warnings.append("memory_insufficient")
        choice = CATALOG[0]
    else:
        choice = fitting[-1]
        installed_fitting = [m for m in fitting if m.name in present]
        if choice.name not in present and installed_fitting:
            choice = installed_fitting[-1]  # reuse instead of downloading
        if choice.min_memory_bytes < 8 * GB:
            warnings.append("memory_low")
    if hardware.os == "windows" and hardware.architecture != "x64":
        warnings.append("architecture_unsupported")
    if not hardware.gpus:
        warnings.append("cpu_only")
    download = sum(m.size_bytes for m in (choice, EMBEDDING) if m.name not in present)
    needed = download + (0 if runtime_installed else RUNTIME_INSTALL_BYTES) + DISK_MARGIN_BYTES
    if hardware.disk_free_bytes is not None and hardware.disk_free_bytes < needed:
        warnings.append("disk_low")
    return Recommendation(
        chat_model=choice.name,
        options=list(CATALOG),
        installed=sorted(present & {m.name for m in (*CATALOG, EMBEDDING)}),
        warnings=warnings,
        download_bytes=download,
    )


def _short(name: str) -> str:
    return name.removesuffix(":latest")
