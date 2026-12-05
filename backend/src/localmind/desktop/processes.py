"""Child processes that end with LocalMind.

On Windows the launcher puts itself in a job object that kills every process in it when the
last handle closes, so the server and the private Ollama (started by the server) end even if
the launcher is killed. Elsewhere (development) children get their own process group and are
stopped on exit; a launcher killed with SIGKILL cannot clean up there.
"""

import ctypes
import logging
import sys

logger = logging.getLogger(__name__)

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
# Lets a process started with CREATE_BREAKAWAY_FROM_JOB leave the job (the update installer,
# which must outlive the LocalMind it stops).
_JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x0800
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DETACHED_PROCESS = 0x00000008
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]  # fmt: skip


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def bind_children_to_this_process() -> bool:
    """Windows: every process started from now on (and their children) is killed when this
    process ends. Returns False where this is not available."""
    if sys.platform != "win32":
        return False
    kernel32 = ctypes.windll.kernel32
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        logger.warning("Could not create a job object")
        return False
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = (
        _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_BREAKAWAY_OK
    )
    if not kernel32.SetInformationJobObject(
        job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        logger.warning("Could not configure the job object")
        return False
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        logger.warning("Could not join the job object")
        return False
    # The handle is deliberately kept open until the process ends.
    return True


def start_detached(command: list[str]) -> None:
    """Start a program that keeps running after LocalMind exits (the update installer)."""
    import subprocess

    flags = 0
    if sys.platform == "win32":
        flags = DETACHED_PROCESS | CREATE_BREAKAWAY_FROM_JOB | subprocess.CREATE_NEW_PROCESS_GROUP
    # The installer path was verified (checksum from a signed release manifest) by the caller.
    subprocess.Popen(  # noqa: S603
        command,
        creationflags=flags,
        start_new_session=sys.platform != "win32",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )
