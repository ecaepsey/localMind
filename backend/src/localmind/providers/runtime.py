"""The local AI runtime as a process (Phase 7): found, installed, started and supervised by the
installed app. Business logic sees only this interface and `RuntimeStatus`."""

from dataclasses import dataclass
from typing import Literal, Protocol

# unmanaged: development, the runtime is run separately; external: an already running
# runtime is used as is; not_installed/unsupported: nothing to run (install offered only
# where a pinned download exists); downloading/installing/starting/running/stopped/failed:
# LocalMind's own private instance.
RuntimeState = Literal[
    "unmanaged",
    "external",
    "not_installed",
    "unsupported",
    "downloading",
    "installing",
    "starting",
    "running",
    "stopped",
    "failed",
]


@dataclass(frozen=True, slots=True)
class RuntimeStatus:
    state: RuntimeState
    base_url: str
    # True when LocalMind runs the runtime itself (and therefore may stop it).
    private: bool
    version: str | None = None
    download_bytes: int = 0
    download_total: int | None = None
    error_code: str | None = None
    error_message: str | None = None


class AIRuntime(Protocol):
    @property
    def base_url(self) -> str: ...

    def status(self) -> RuntimeStatus: ...

    async def start(self) -> None:
        """Start (and keep restarting) the private runtime if one is installed."""

    async def stop(self) -> None:
        """Stop the private runtime if LocalMind started it; never an external one."""

    def install(self) -> bool:
        """Begin downloading and installing the runtime in the background; False if that is
        not possible or already running."""

    async def cancel_install(self) -> None: ...
