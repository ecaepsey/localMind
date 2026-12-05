"""Runs document processing in a child process with a time limit.

PDF parsing runs native code on untrusted files. In a child process a hang is stopped by the
time limit and a crash only ends the child, never the server. The `spawn` start method is used
on every platform (it is the only one on Windows, and it is safe with threads); frozen builds
must call `multiprocessing.freeze_support()` at startup, which `__main__` does.
"""

import asyncio
import multiprocessing
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Any, Protocol

from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.formats import DocumentFormat
from localmind.modules.documents.pipeline import ProcessedFile, ProcessingFailure, process_file

_CONTEXT = multiprocessing.get_context("spawn")


class _Receiver(Protocol):
    """The receiving end of a pipe (Connection on POSIX, PipeConnection on Windows)."""

    def poll(self, timeout: float | None = ...) -> bool: ...

    def recv(self) -> Any: ...


async def run_isolated(
    path: Path, document_format: DocumentFormat, config: ChunkingConfig, time_limit: float
) -> ProcessedFile | ProcessingFailure:
    receiver, sender = _CONTEXT.Pipe(duplex=False)
    process = _CONTEXT.Process(
        target=_child, args=(sender, path, document_format, config), daemon=True
    )
    process.start()
    sender.close()
    try:
        return await asyncio.to_thread(_wait, receiver, process, time_limit)
    finally:
        # Also reached when the job is cancelled (document deleted, app shutting down).
        if process.is_alive():
            process.kill()
        await asyncio.to_thread(process.join, 5)
        receiver.close()


def _child(
    sender: Connection, path: Path, document_format: DocumentFormat, config: ChunkingConfig
) -> None:
    try:
        result: ProcessedFile | ProcessingFailure = process_file(path, document_format, config)
    except MemoryError:
        result = ProcessingFailure("document_too_complex", "The document is too large to process.")
    except Exception as exc:
        # Any unexpected failure marks the document FAILED. Only the error type is reported:
        # messages and tracebacks may contain document text.
        result = ProcessingFailure(
            "processing_failed", f"The document could not be processed ({type(exc).__name__})."
        )
    sender.send(result)
    sender.close()


def _wait(
    receiver: _Receiver, process: BaseProcess, timeout: float
) -> ProcessedFile | ProcessingFailure:
    try:
        # On Windows, waiting on a pipe whose writer died raises BrokenPipeError.
        if not receiver.poll(timeout):
            process.kill()
            return ProcessingFailure(
                "processing_timeout",
                f"Processing took longer than {timeout:.0f} seconds and was stopped.",
            )
        result: ProcessedFile | ProcessingFailure = receiver.recv()
    except (EOFError, OSError):
        # The child ended without a result: it crashed or was killed.
        return ProcessingFailure("processing_failed", "The document could not be processed.")
    return result
