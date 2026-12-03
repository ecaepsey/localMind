import asyncio
import hashlib
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from localmind.db import Database
from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.formats import FORMATS_BY_EXTENSION, DocumentFormat
from localmind.modules.documents.isolation import _CONTEXT, _wait, run_isolated
from localmind.modules.documents.models import Document
from localmind.modules.documents.pipeline import ProcessedFile, ProcessingFailure, process_file
from localmind.modules.documents.repository import DocumentRepository
from localmind.modules.documents.storage import DocumentStorage, new_document_id
from localmind.modules.documents.worker import DocumentProcessor
from tests.pdf_builder import build_pdf

CONFIG = ChunkingConfig(target_tokens=60, overlap_tokens=10, max_tokens=80)
MARKDOWN = b"# Guide\n\n" + b"\n\n".join(
    f"Paragraph {i} about port {8000 + i}.".encode() for i in range(30)
)


class Env:
    def __init__(self, tmp_path: Path) -> None:
        db = Database(tmp_path / "localmind.db")
        db.initialize()
        self.db_path = db.path
        self.repo = DocumentRepository(db)
        self.storage = DocumentStorage(tmp_path / "documents")

    def add(self, name: str, data: bytes) -> Document:
        info = FORMATS_BY_EXTENSION[Path(name).suffix]
        document_id = new_document_id()
        with self.storage.incoming(max_bytes=10**7) as incoming:
            incoming.write(data)
            relative = self.storage.store(incoming, document_id, info.extension)
        now = datetime.now(UTC)
        return self.repo.create(
            Document(
                id=document_id,
                original_filename=name,
                storage_path=relative,
                mime_type=info.mime_type,
                file_size=len(data),
                checksum=hashlib.sha256(data).hexdigest(),
                status="uploaded",
                created_at=now,
                updated_at=now,
            )
        )

    def get(self, document_id: str) -> Document:
        document = self.repo.get(document_id)
        assert document is not None
        return document

    def processor(self, runner: object = None, concurrency: int = 1) -> DocumentProcessor:
        return DocumentProcessor(
            self.repo,
            self.storage,
            CONFIG,
            concurrency=concurrency,
            time_limit=30,
            runner=runner or in_process,  # type: ignore[arg-type]
        )


async def in_process(
    path: Path, fmt: DocumentFormat, config: ChunkingConfig, time_limit: float
) -> ProcessedFile | ProcessingFailure:
    return await asyncio.to_thread(process_file, path, fmt, config)


class Gate:
    """A runner that blocks until released, counting concurrent jobs."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.started = asyncio.Event()
        self.running = 0
        self.peak = 0
        self.calls = 0

    async def __call__(
        self, path: Path, fmt: DocumentFormat, config: ChunkingConfig, time_limit: float
    ) -> ProcessedFile | ProcessingFailure:
        self.calls += 1
        self.running += 1
        self.peak = max(self.peak, self.running)
        self.started.set()
        try:
            await self.release.wait()
            return await in_process(path, fmt, config, time_limit)
        finally:
            self.running -= 1


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


async def run_until_idle(processor: DocumentProcessor) -> None:
    await processor.start()
    try:
        await asyncio.wait_for(processor.wait_idle(), 10)
    finally:
        await processor.stop()


async def test_uploaded_document_is_processed(env: Env) -> None:
    document = env.add("guide.md", MARKDOWN)
    await run_until_idle(env.processor())
    processed = env.get(document.id)
    assert processed.status == "processed"
    assert processed.chunk_count > 2
    assert processed.chunking_config == CONFIG.to_json()
    assert processed.text_preview.startswith("# Guide\n\nParagraph 0")
    chunks, total = env.repo.chunks(document.id, limit=1000)
    assert total == processed.chunk_count
    assert all(c.section_path == ("Guide",) for c in chunks)


async def test_failed_processing_records_error(env: Env) -> None:
    document = env.add("broken.pdf", b"%PDF-1.4 not really")
    await run_until_idle(env.processor())
    failed = env.get(document.id)
    assert (failed.status, failed.error_code, failed.chunk_count) == ("failed", "pdf_corrupted", 0)


async def test_retry_after_failure(env: Env) -> None:
    attempts = 0

    async def flaky(
        path: Path, fmt: DocumentFormat, config: ChunkingConfig, time_limit: float
    ) -> ProcessedFile | ProcessingFailure:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return ProcessingFailure("processing_timeout", "Too slow")
        return await in_process(path, fmt, config, time_limit)

    document = env.add("guide.md", MARKDOWN)
    processor = env.processor(flaky)
    await processor.start()
    try:
        await asyncio.wait_for(processor.wait_idle(), 10)
        assert env.get(document.id).error_code == "processing_timeout"
        _, reset = env.repo.reset(document.id, ["failed"])
        assert reset
        processor.notify()
        await asyncio.wait_for(processor.wait_idle(), 10)
    finally:
        await processor.stop()
    retried = env.get(document.id)
    assert (retried.status, retried.error_code) == ("processed", None)


async def test_interrupted_processing_recovers_after_restart(env: Env) -> None:
    document = env.add("guide.md", MARKDOWN)
    assert env.repo.claim_next() is not None  # the app stopped while this job was running
    restarted = Env.__new__(Env)
    restarted.repo = DocumentRepository(Database(env.db_path))
    restarted.storage = env.storage
    await run_until_idle(restarted.processor())
    assert env.get(document.id).status == "processed"
    assert env.get(document.id).generation == 1


async def test_reprocess_does_not_duplicate_chunks(env: Env) -> None:
    document = env.add("guide.md", MARKDOWN)
    processor = env.processor()
    await processor.start()
    try:
        await asyncio.wait_for(processor.wait_idle(), 10)
        first = env.repo.chunks(document.id, limit=1000)[0]
        env.repo.reset(document.id, ["processed", "failed"])
        processor.notify()
        await asyncio.wait_for(processor.wait_idle(), 10)
    finally:
        await processor.stop()
    second = env.repo.chunks(document.id, limit=1000)[0]
    assert [c.content for c in second] == [c.content for c in first]
    assert [c.chunk_index for c in second] == list(range(len(first)))


async def test_concurrency_is_limited(env: Env) -> None:
    ids = [env.add(f"doc{i}.md", MARKDOWN + str(i).encode()).id for i in range(5)]
    gate = Gate()
    processor = env.processor(gate, concurrency=2)
    await processor.start()
    try:
        await asyncio.wait_for(gate.started.wait(), 5)
        await asyncio.sleep(0.1)
        assert gate.running == 2
        assert env.repo.stats().processing == 2
        gate.release.set()
        await asyncio.wait_for(processor.wait_idle(), 10)
    finally:
        await processor.stop()
    assert gate.peak == 2
    assert gate.calls == 5
    assert {env.get(i).status for i in ids} == {"processed"}


async def test_delete_during_processing(env: Env) -> None:
    doomed = env.add("doomed.md", MARKDOWN)
    other = env.add("other.md", MARKDOWN + b"!")
    gate = Gate()
    processor = env.processor(gate)
    await processor.start()
    try:
        await asyncio.wait_for(gate.started.wait(), 5)
        assert processor.is_running(doomed.id)
        await processor.cancel(doomed.id)
        assert env.repo.delete(doomed.id) is not None
        assert env.storage.delete(doomed.id)
        gate.release.set()
        await asyncio.wait_for(processor.wait_idle(), 10)
    finally:
        await processor.stop()
    assert env.repo.get(doomed.id) is None
    assert env.repo.chunks(doomed.id)[1] == 0
    assert not (env.storage.root / doomed.id).exists()
    assert env.get(other.id).status == "processed"


async def test_reprocess_during_processing_discards_the_old_job(env: Env) -> None:
    document = env.add("guide.md", MARKDOWN)
    gate = Gate()
    processor = env.processor(gate)
    await processor.start()
    try:
        await asyncio.wait_for(gate.started.wait(), 5)
        _, reset = env.repo.reset(document.id, ["processing"])
        assert reset
        await processor.cancel(document.id)
        processor.notify()
        gate.release.set()
        await asyncio.wait_for(processor.wait_idle(), 10)
    finally:
        await processor.stop()
    final = env.get(document.id)
    assert (final.status, final.generation) == ("processed", 1)
    chunks, total = env.repo.chunks(document.id, limit=1000)
    assert total == final.chunk_count
    assert [c.chunk_index for c in chunks] == list(range(total))


async def test_startup_sweeps_files_without_documents(env: Env) -> None:
    kept = env.add("kept.md", MARKDOWN)
    orphan = new_document_id()
    (env.storage.root / orphan).mkdir()
    await run_until_idle(env.processor())
    assert (env.storage.root / kept.id).is_dir()
    assert not (env.storage.root / orphan).exists()


# The real child process


async def test_isolated_run_processes_a_pdf(env: Env) -> None:
    document = env.add("guide.pdf", build_pdf([["Page one text."], ["Ошибка E-42."]]))
    result = await run_isolated(env.storage.path(document.storage_path), "pdf", CONFIG, 60)
    assert isinstance(result, ProcessedFile)
    assert result.page_count == 2
    assert [(c.page_start, c.page_end) for c in result.chunks] == [(1, 2)]
    assert "Ошибка E-42." in result.chunks[0].content


async def test_isolated_run_reports_extraction_errors(env: Env) -> None:
    document = env.add("secret.pdf", build_pdf([["x"]], user_password="pw"))
    result = await run_isolated(env.storage.path(document.storage_path), "pdf", CONFIG, 60)
    assert result == ProcessingFailure(
        "pdf_encrypted", "The PDF is password-protected. Remove the password and upload it again."
    )


async def test_isolated_run_is_stopped_at_the_time_limit(env: Env) -> None:
    document = env.add("guide.md", MARKDOWN)
    result = await run_isolated(env.storage.path(document.storage_path), "markdown", CONFIG, 0.01)
    assert isinstance(result, ProcessingFailure)
    assert result.code == "processing_timeout"


def test_crashed_child_is_reported_as_failure() -> None:
    receiver, sender = _CONTEXT.Pipe(duplex=False)
    process = _CONTEXT.Process(target=os._exit, args=(3,))
    process.start()
    sender.close()
    result = _wait(receiver, process, 30)
    process.join()
    assert result == ProcessingFailure("processing_failed", "The document could not be processed.")
