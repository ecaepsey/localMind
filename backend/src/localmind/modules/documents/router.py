import asyncio
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import FileResponse

from localmind.api.deps import CollectionRepositoryDep, DocumentServiceDep
from localmind.core.errors import AppError
from localmind.modules.documents.models import DocumentStatus
from localmind.modules.documents.repository import DocumentFilter
from localmind.modules.documents.schemas import (
    BulkActionSchema,
    BulkResultSchema,
    ChunkListSchema,
    ChunkSchema,
    CollectionFilter,
    DocumentDetailSchema,
    DocumentListSchema,
    DocumentSchema,
    DocumentStatsSchema,
    DocumentStatusSchema,
    DocumentUpdateSchema,
)
from localmind.modules.documents.service import BulkFailure, BulkResult

router = APIRouter(prefix="/documents", tags=["documents"])

DocumentId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=200)]

_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


@router.post("", status_code=201, openapi_extra=_UPLOAD_BODY)
async def upload_document(request: Request, service: DocumentServiceDep) -> DocumentSchema:
    """Upload one PDF, Markdown or TXT file as multipart field `file`."""
    length = request.headers.get("content-length")
    document = await service.upload(
        request.headers.get("content-type", ""),
        int(length) if length and length.isdigit() else None,
        request.stream(),
    )
    return DocumentSchema.from_domain(document)


@router.get("")
async def list_documents(
    service: DocumentServiceDep,
    q: Annotated[str, Query(max_length=200)] = "",
    status: DocumentStatus | None = None,
    enabled: bool | None = None,
    collection: Annotated[CollectionFilter | None, Query()] = None,
    offset: Offset = 0,
    limit: Limit = 50,
) -> DocumentListSchema:
    """`collection` is a collection id, or `none` for documents in no collection."""
    items, total, stats = await service.list_documents(
        query=q.strip(),
        status=status,
        offset=offset,
        limit=limit,
        enabled=enabled,
        collection_id=collection,
    )
    return DocumentListSchema(
        items=[DocumentSchema.from_domain(d) for d in items],
        total=total,
        offset=offset,
        limit=limit,
        stats=DocumentStatsSchema.from_domain(stats),
        max_upload_bytes=service.max_upload_bytes,
    )


@router.post("/bulk")
async def bulk_action(
    body: BulkActionSchema, service: DocumentServiceDep, collections: CollectionRepositoryDep
) -> BulkResultSchema:
    """Apply one action to many documents. Each document succeeds or fails on its own."""
    if body.document_ids is not None:
        ids = list(dict.fromkeys(body.document_ids))
    else:
        assert body.filter is not None
        f = body.filter
        ids = await service.matching_ids(DocumentFilter(f.q, f.status, f.enabled, f.collection))
    if body.action in ("enable", "disable"):
        existing = await asyncio.to_thread(service.repository.ids)
        found = [i for i in ids if i in existing]
        await service.set_enabled(found, body.action == "enable")
        result = _found_result(ids, found)
    elif body.action in ("add_to_collection", "remove_from_collection"):
        assert body.collection_id is not None
        collection_id = body.collection_id
        if await asyncio.to_thread(collections.get, collection_id) is None:
            raise AppError(
                "collection_not_found", "The collection does not exist.", status_code=404
            )
        existing = await asyncio.to_thread(service.repository.ids)
        found = [i for i in ids if i in existing]
        if body.action == "add_to_collection":
            await asyncio.to_thread(collections.add_documents, collection_id, found)
        else:
            await asyncio.to_thread(collections.remove_documents, collection_id, found)
        result = _found_result(ids, found)
    else:
        result = await service.bulk(body.action, ids)
    return BulkResultSchema.from_domain(result)


def _found_result(requested: list[str], found: list[str]) -> BulkResult:
    present = set(found)
    return BulkResult(
        succeeded=found,
        failed=[
            BulkFailure(i, "document_not_found", "The document does not exist.")
            for i in requested
            if i not in present
        ],
    )


@router.get("/{document_id}")
async def get_document(
    document_id: DocumentId, service: DocumentServiceDep
) -> DocumentDetailSchema:
    return DocumentDetailSchema.from_domain(await service.get(document_id))


@router.get("/{document_id}/status")
async def get_document_status(
    document_id: DocumentId, service: DocumentServiceDep
) -> DocumentStatusSchema:
    return DocumentStatusSchema.from_domain(await service.get(document_id))


@router.get("/{document_id}/chunks")
async def list_chunks(
    document_id: DocumentId,
    service: DocumentServiceDep,
    offset: Offset = 0,
    limit: Limit = 50,
) -> ChunkListSchema:
    items, total = await service.chunks(document_id, offset=offset, limit=limit)
    return ChunkListSchema(
        items=[ChunkSchema.from_domain(c) for c in items], total=total, offset=offset, limit=limit
    )


@router.get("/{document_id}/file", response_class=FileResponse)
async def download_document(document_id: DocumentId, service: DocumentServiceDep) -> FileResponse:
    """The original file, for viewing in the browser (PDFs open at a page with `#page=N`).

    Served inline with a fixed type from the stored format, never sniffed; text formats get
    a policy that forbids loading or running anything.
    """
    document = await service.get(document_id)
    path = await asyncio.to_thread(service.file_path, document)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if document.mime_type != "application/pdf":
        headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    media_type = (
        document.mime_type
        if document.mime_type == "application/pdf"
        else "text/plain; charset=utf-8"
    )
    return FileResponse(
        path,
        media_type=media_type,
        filename=document.original_filename,
        content_disposition_type="inline",
        headers=headers,
    )


@router.patch("/{document_id}")
async def update_document(
    document_id: DocumentId,
    body: DocumentUpdateSchema,
    service: DocumentServiceDep,
    collections: CollectionRepositoryDep,
) -> DocumentSchema:
    """Rename, enable or disable, or set the collections of a document."""
    document = await service.get(document_id)
    if body.collection_ids is not None:
        wanted = list(dict.fromkeys(body.collection_ids))
        known = await asyncio.to_thread(collections.existing_ids, wanted)
        if len(known) != len(wanted):
            raise AppError(
                "collection_not_found", "One of the collections does not exist.", status_code=422
            )
    if body.filename is not None:
        document = await service.rename(document_id, body.filename)
    if body.enabled is not None:
        await service.set_enabled([document_id], body.enabled)
    if body.collection_ids is not None:
        await asyncio.to_thread(
            collections.set_document_collections, document_id, body.collection_ids
        )
    return DocumentSchema.from_domain(await service.get(document.id))


@router.post("/{document_id}/replace", openapi_extra=_UPLOAD_BODY)
async def replace_document(
    document_id: DocumentId, request: Request, service: DocumentServiceDep
) -> DocumentSchema:
    """Upload a newer version (multipart field `file`); the document keeps its id,
    collections and enabled flag and is processed again."""
    length = request.headers.get("content-length")
    document = await service.replace(
        document_id,
        request.headers.get("content-type", ""),
        int(length) if length and length.isdigit() else None,
        request.stream(),
    )
    return DocumentSchema.from_domain(document)


@router.post("/{document_id}/cancel")
async def cancel_document(document_id: DocumentId, service: DocumentServiceDep) -> DocumentSchema:
    return DocumentSchema.from_domain(await service.cancel(document_id))


@router.post("/{document_id}/retry")
async def retry_document(document_id: DocumentId, service: DocumentServiceDep) -> DocumentSchema:
    return DocumentSchema.from_domain(await service.retry(document_id))


@router.post("/{document_id}/reprocess")
async def reprocess_document(
    document_id: DocumentId, service: DocumentServiceDep
) -> DocumentSchema:
    return DocumentSchema.from_domain(await service.reprocess(document_id))


@router.delete("/{document_id}", status_code=204)
async def delete_document(document_id: DocumentId, service: DocumentServiceDep) -> Response:
    await service.delete(document_id)
    return Response(status_code=204)
