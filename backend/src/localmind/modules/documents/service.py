"""Document management: upload, listing, retry, reprocess and delete.

Blocking SQLite and filesystem calls run in worker threads so the event loop (and with it
chat streaming) is never held up.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path

from localmind.core.errors import AppError
from localmind.modules.documents.extraction import ExtractionError
from localmind.modules.documents.extraction.text import decode_text
from localmind.modules.documents.models import Document, DocumentStats, DocumentStatus, StoredChunk
from localmind.modules.documents.repository import DocumentRepository, DuplicateDocumentError
from localmind.modules.documents.storage import DocumentStorage, IncomingFile, new_document_id
from localmind.modules.documents.upload import ReceivedFile, receive_file
from localmind.modules.documents.worker import DocumentProcessor

logger = logging.getLogger(__name__)

# Statuses from which each action is allowed. Reprocessing a queued document is a no-op.
RETRYABLE: tuple[DocumentStatus, ...] = ("failed",)
REPROCESSABLE: tuple[DocumentStatus, ...] = ("processed", "failed", "processing")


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

    async def upload(
        self, content_type: str, content_length: int | None, body: AsyncIterator[bytes]
    ) -> Document:
        received = await receive_file(
            content_type, content_length, body, self.storage, self.max_upload_bytes
        )
        with received.incoming:
            _check_content(received)
            document = await asyncio.to_thread(self._store, received)
        logger.info("Document %s uploaded (%d bytes)", document.id, document.file_size)
        self.processor.notify()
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
        self, *, query: str, status: DocumentStatus | None, offset: int, limit: int
    ) -> tuple[list[Document], int, DocumentStats]:
        def load() -> tuple[list[Document], int, DocumentStats]:
            items, total = self.repository.list_documents(
                query=query, status=status, offset=offset, limit=limit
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

    async def delete(self, document_id: str) -> None:
        # Stop a running job first, so its child process no longer holds the file open.
        await self.processor.cancel(document_id)
        document = await asyncio.to_thread(self.repository.delete, document_id)
        if document is None:
            raise _not_found()
        # If the files cannot be removed now, the startup sweep removes them.
        await asyncio.to_thread(self.storage.delete, document_id)
        logger.info("Document %s deleted", document_id)
        self._removed()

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
