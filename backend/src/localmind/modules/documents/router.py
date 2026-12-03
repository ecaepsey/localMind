import asyncio
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response
from fastapi.responses import FileResponse

from localmind.api.deps import DocumentServiceDep
from localmind.modules.documents.models import DocumentStatus
from localmind.modules.documents.schemas import (
    ChunkListSchema,
    ChunkSchema,
    DocumentDetailSchema,
    DocumentListSchema,
    DocumentSchema,
    DocumentStatsSchema,
    DocumentStatusSchema,
)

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
    offset: Offset = 0,
    limit: Limit = 50,
) -> DocumentListSchema:
    items, total, stats = await service.list_documents(
        query=q.strip(), status=status, offset=offset, limit=limit
    )
    return DocumentListSchema(
        items=[DocumentSchema.from_domain(d) for d in items],
        total=total,
        offset=offset,
        limit=limit,
        stats=DocumentStatsSchema.from_domain(stats),
        max_upload_bytes=service.max_upload_bytes,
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
