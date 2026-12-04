"""Document management: upload, listing, rename, replace, enable, retry, reprocess, cancel
and delete.

Blocking SQLite and filesystem calls run in worker threads so the event loop (and with it
chat streaming) is never held up.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from localmind.core.errors import AppError
from localmind.modules.documents.extraction import ExtractionError
from localmind.modules.documents.extraction.text import decode_text
from localmind.modules.documents.models import Document, DocumentStats, DocumentStatus, StoredChunk
from localmind.modules.documents.repository import (
    DocumentFilter,
    DocumentRepository,
    DuplicateDocumentError,
)
from localmind.modules.documents.storage import DocumentStorage, IncomingFile, new_document_id
from localmind.modules.documents.upload import ReceivedFile, receive_file, sanitize_filename
from localmind.modules.documents.worker import DocumentProcessor

logger = logging.getLogger(__name__)

# Statuses from which each action is allowed. Reprocessing a queued document is a no-op.
RETRYABLE: tuple[DocumentStatus, ...] = ("failed",)
REPROCESSABLE: tuple[DocumentStatus, ...] = ("processed", "failed", "processing")
# Most documents one bulk request may change.
MAX_BULK = 1000


@dataclass(frozen=True, slots=True)
class BulkFailure:
    document_id: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class BulkResult:
    succeeded: list[str]
    failed: list[BulkFailure]


class DocumentService:
    def __init__(
        self,
        repository: DocumentRepository,
        storage: DocumentStorage,
        processor: DocumentProcessor,
        *,
        max_upload_bytes: int,
        on_removed: Callable[[], None] | None = None,
    ) -> None:
        self.repository = repository
        self.storage = storage
        self.processor = processor
        self.max_upload_bytes = max_upload_bytes
        # Called after chunks were removed (delete, reprocess), e.g. to prune search indexes.
        self.on_removed = on_removed
        # Called before stored files change (upload, replace, delete); raises to refuse, e.g.
        # while a backup copies the files.
        self.before_file_change: Callable[[], None] | None = None

    async def upload(
        self, content_type: str, content_length: int | None, body: AsyncIterator[bytes]
    ) -> Document:
        self._check_file_change()
        received = await receive_file(
            content_type, content_length, body, self.storage, self.max_upload_bytes
        )
        with received.incoming:
            _check_content(received)
            self._check_file_change()
            document = await asyncio.to_thread(self._store, received)
        logger.info("Document %s uploaded (%d bytes)", document.id, document.file_size)
        self.processor.notify()
        return document

    async def replace(
        self,
        document_id: str,
        content_type: str,
        content_length: int | None,
        body: AsyncIterator[bytes],
    ) -> Document:
        """Upload a newer version of a document: same id, collections and enabled flag; the
        new file is processed and indexed again. Citations of the old text show "changed"."""
        await self.get(document_id)
        self._check_file_change()
        received = await receive_file(
            content_type, content_length, body, self.storage, self.max_upload_bytes
        )
        with received.incoming:
            _check_content(received)
            self._check_file_change()
            # Stop a running job first, so it cannot save results for the old file.
            await self.processor.cancel(document_id)
            document = await asyncio.to_thread(self._store_replacement, document_id, received)
        logger.info("Document %s replaced (%d bytes)", document.id, document.file_size)
        self.processor.notify()
        self._removed()
        return document

    def _store_replacement(self, document_id: str, received: ReceivedFile) -> Document:
        incoming = received.incoming
        current = self.repository.get(document_id)
        if current is None:
            raise _not_found()
        if current.checksum == incoming.checksum:
            raise AppError(
                "document_unchanged",
                "This file is identical to the current version of the document.",
                status_code=409,
            )
        relative = self.storage.store_replacement(incoming, document_id, received.format.extension)
        try:
            document, previous = self.repository.replace_file(
                document_id,
                filename=received.filename,
                storage_path=relative,
                mime_type=received.format.mime_type,
                file_size=incoming.size,
                checksum=incoming.checksum,
            )
        except DuplicateDocumentError as exc:
            self.storage.delete_file(relative)
            raise _duplicate(exc.existing) from None
        except BaseException:
            self.storage.delete_file(relative)
            raise
        if document is None:
            self.storage.delete_file(relative)
            raise _not_found()
        if previous and previous != relative:
            self.storage.delete_file(previous)
        return document

    def _store(self, received: ReceivedFile) -> Document:
        incoming = received.incoming
        existing = self.repository.get_by_checksum(incoming.checksum)
        if existing is not None:
            raise _duplicate(existing)
        document_id = new_document_id()
        relative = self.storage.store(incoming, document_id, received.format.extension)
        now = datetime.now(UTC)
        try:
            return self.repository.create(
                Document(
                    id=document_id,
                    original_filename=received.filename,
                    storage_path=relative,
                    mime_type=received.format.mime_type,
                    file_size=incoming.size,
                    checksum=incoming.checksum,
                    status="uploaded",
                    created_at=now,
                    updated_at=now,
                )
            )
        except DuplicateDocumentError as exc:
            # The same file was uploaded concurrently and the other request won.
            self.storage.delete(document_id)
            raise _duplicate(exc.existing) from None
        except BaseException:
            self.storage.delete(document_id)
            raise

    async def list_documents(
        self,
        *,
        query: str,
        status: DocumentStatus | None,
        offset: int,
        limit: int,
        enabled: bool | None = None,
        collection_id: str | None = None,
    ) -> tuple[list[Document], int, DocumentStats]:
        def load() -> tuple[list[Document], int, DocumentStats]:
            items, total = self.repository.list_documents(
                query=query,
                status=status,
                offset=offset,
                limit=limit,
                enabled=enabled,
                collection_id=collection_id,
            )
            return items, total, self.repository.stats()

        return await asyncio.to_thread(load)

    async def get(self, document_id: str) -> Document:
        document = await asyncio.to_thread(self.repository.get, document_id)
        if document is None:
            raise _not_found()
        return document

    def file_path(self, document: Document) -> Path:
        """Location of the stored original; `file_missing` (404) if it is gone."""
        try:
            path = self.storage.path(document.storage_path)
        except ValueError:
            path = None
        if path is None or not path.is_file():
            raise AppError("file_missing", "The stored file is missing.", status_code=404)
        return path

    async def chunks(
        self, document_id: str, *, offset: int, limit: int
    ) -> tuple[list[StoredChunk], int]:
        await self.get(document_id)
        return await asyncio.to_thread(
            lambda: self.repository.chunks(document_id, offset=offset, limit=limit)
        )

    async def retry(self, document_id: str) -> Document:
        document, reset = await asyncio.to_thread(self.repository.reset, document_id, RETRYABLE)
        if document is None:
            raise _not_found()
        if not reset:
            raise AppError(
                "document_not_failed",
                "Only documents whose processing failed can be retried.",
                status_code=409,
            )
        self.processor.notify()
        return document

    async def reprocess(self, document_id: str) -> Document:
        document, reset = await asyncio.to_thread(self.repository.reset, document_id, REPROCESSABLE)
        if document is None:
            raise _not_found()
        if reset:
            # A running job for the old generation is stopped; its result would be discarded.
            await self.processor.cancel(document_id)
            self.processor.notify()
            self._removed()
        return document

    async def rename(self, document_id: str, filename: str) -> Document:
        name = sanitize_filename(filename)
        if not name:
            raise AppError("invalid_filename", "Enter a name for the document.", status_code=422)
        document = await asyncio.to_thread(self.repository.rename, document_id, name)
        if document is None:
            raise _not_found()
        return document

    async def set_enabled(self, document_ids: Sequence[str], enabled: bool) -> int:
        """Enable or disable documents for retrieval; takes effect on the next search."""
        changed = await asyncio.to_thread(self.repository.set_enabled, document_ids, enabled)
        logger.info("%d document(s) %s", changed, "enabled" if enabled else "disabled")
        return changed

    async def cancel(self, document_id: str) -> Document:
        document, cancelled = await asyncio.to_thread(self.repository.cancel, document_id)
        if document is None:
            raise _not_found()
        if not cancelled:
            raise AppError(
                "document_not_pending",
                "Only documents that are waiting or being processed can be cancelled.",
                status_code=409,
            )
        await self.processor.cancel(document_id)
        return document

    async def matching_ids(self, document_filter: DocumentFilter) -> list[str]:
        return await asyncio.to_thread(self.repository.matching_ids, document_filter, MAX_BULK)

    async def bulk(self, action: str, document_ids: Sequence[str]) -> BulkResult:
        """Apply retry, reprocess, cancel or delete to each document; one failure does not
        stop the others."""
        operations: dict[str, Callable[[str], Awaitable[object]]] = {
            "retry": self.retry,
            "reprocess": self.reprocess,
            "cancel": self.cancel,
            "delete": self.delete,
        }
        operation = operations[action]
        succeeded: list[str] = []
        failed: list[BulkFailure] = []
        for document_id in dict.fromkeys(document_ids):
            try:
                await operation(document_id)
            except AppError as exc:
                failed.append(BulkFailure(document_id, exc.code, exc.message))
            else:
                succeeded.append(document_id)
        return BulkResult(succeeded, failed)

    async def delete(self, document_id: str) -> None:
        self._check_file_change()
        # Stop a running job first, so its child process no longer holds the file open.
        await self.processor.cancel(document_id)
        document = await asyncio.to_thread(self.repository.delete, document_id)
        if document is None:
            raise _not_found()
        # If the files cannot be removed now, the startup sweep removes them.
        await asyncio.to_thread(self.storage.delete, document_id)
        logger.info("Document %s deleted", document_id)
        self._removed()

    def _check_file_change(self) -> None:
        if self.before_file_change is not None:
            self.before_file_change()

    def _removed(self) -> None:
        if self.on_removed is not None:
            self.on_removed()


def _check_content(received: ReceivedFile) -> None:
    """Reject files whose content does not match their extension."""
    incoming: IncomingFile = received.incoming
    if incoming.size == 0:
        raise AppError("file_empty", "The file is empty.")
    if received.format.format == "pdf":
        valid = b"%PDF-" in incoming.head[:1024]
    else:
        try:
            decode_text(incoming.head)
            valid = True
        except ExtractionError:
            valid = False
    if not valid:
        raise AppError(
            "invalid_file_content",
            "The file content does not match its type. Check that it is a real "
            f"{received.format.extension} file.",
        )


def _duplicate(existing: Document) -> AppError:
    return AppError(
        "document_duplicate",
        f"This file has already been uploaded as “{existing.original_filename}”.",
        status_code=409,
        details={"document_id": existing.id, "filename": existing.original_filename},
    )


def _not_found() -> AppError:
    return AppError("document_not_found", "The document does not exist.", status_code=404)
