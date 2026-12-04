"""Run one check command with a time limit, cleanly (used by check.sh; standard library only).

- The command runs in its own process group (session on POSIX), so a timeout or Ctrl+C stops
  the command and every process it started, not only the first one.
- If whatever started this runner disappears (a terminal closed, a wrapper killed), the
  command is stopped too instead of running on unattended.
- Temporary files go to a fresh folder under the system temporary directory (TMPDIR, TEMP and
  TMP point there), which is removed afterwards, also when the command fails or is
  interrupted.

Usage: run_step.py --timeout SECONDS [--name NAME] -- COMMAND [ARGS...]
Exit status: the command's, 124 on timeout, 130 when interrupted.
"""

import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import FrameType

TIMEOUT_STATUS = 124
INTERRUPTED_STATUS = 130
# After asking the processes to stop, how long to wait before killing them.
GRACE_SECONDS = 5.0
# How often to check the command, the time limit and the parent process.
POLL_SECONDS = 0.5


class _Interrupted(Exception):
    pass


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Terminate the command's whole process group, then kill what is left."""
    if process.poll() is not None and os.name != "posix":
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        else:
            # /T stops the whole process tree.
            subprocess.run(  # noqa: S603 - fixed arguments, Windows' own tool
                ["taskkill", "/T", "/PID", str(process.pid)],  # noqa: S607
                capture_output=True,
                check=False,
            )
    except (ProcessLookupError, PermissionError):
        return
    try:
        process.wait(GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        pass
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            subprocess.run(  # noqa: S603 - fixed arguments, Windows' own tool
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],  # noqa: S607
                capture_output=True,
                check=False,
            )
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()


def run(command: list[str], timeout: float, name: str) -> int:
    temp = tempfile.mkdtemp(prefix="localmind-check-")
    env = {**os.environ, "TMPDIR": temp, "TEMP": temp, "TMP": temp}

    def interrupted(signum: int, frame: FrameType | None) -> None:
        raise _Interrupted

    previous = {s: signal.signal(s, interrupted) for s in (signal.SIGINT, signal.SIGTERM)}
    started = time.monotonic()
    parent = os.getppid()
    process: subprocess.Popen[bytes] | None = None
    try:
        # Runs the developer's own check command, given on the command line.
        process = subprocess.Popen(  # noqa: S603
            command,
            env=env,
            start_new_session=os.name == "posix",
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        deadline = started + timeout
        while True:
            try:
                return process.wait(max(min(POLL_SECONDS, deadline - time.monotonic()), 0.01))
            except subprocess.TimeoutExpired:
                pass
            if time.monotonic() >= deadline:
                print(f"\n{name}: stopped after {timeout:.0f} s (time limit)", file=sys.stderr)
                _stop(process)
                return TIMEOUT_STATUS
            if os.getppid() != parent:
                print(f"\n{name}: stopped (the process that started it is gone)", file=sys.stderr)
                _stop(process)
                return INTERRUPTED_STATUS
    except _Interrupted:
        print(f"\n{name}: interrupted", file=sys.stderr)
        if process is not None:
            _stop(process)
        return INTERRUPTED_STATUS
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if process is not None and process.poll() is None:
            _stop(process)
        shutil.rmtree(temp, ignore_errors=True)
        if process is not None:
            elapsed = time.monotonic() - started
            print(f"{name}: {elapsed:.1f} s", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--name", default="")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("no command given")
    return run(command, args.timeout, args.name or " ".join(command))


if __name__ == "__main__":
    sys.exit(main())
