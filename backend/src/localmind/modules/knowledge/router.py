from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from localmind.api.deps import DocumentServiceDep, KnowledgeServiceDep
from localmind.modules.knowledge.schemas import (
    DocumentIndexingListSchema,
    DocumentIndexingSchema,
    EmbeddingModelSchema,
    KnowledgeStatusSchema,
    ReindexRequest,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(tags=["knowledge"])

DocumentId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]


@router.get("/knowledge/status")
async def knowledge_status(service: KnowledgeServiceDep) -> KnowledgeStatusSchema:
    return KnowledgeStatusSchema.from_domain(await service.status())


@router.post("/knowledge/search")
async def search(body: SearchRequest, service: KnowledgeServiceDep) -> SearchResponse:
    result = await service.search(
        body.query, body.top_k, body.mode, body.document_ids, body.collection_ids
    )
    return SearchResponse.from_domain(result)


@router.get("/knowledge/indexing")
async def document_indexing(
    service: KnowledgeServiceDep,
    document_id: Annotated[list[str] | None, Query(max_length=500)] = None,
) -> DocumentIndexingListSchema:
    """Indexing status of processed documents (all, or those given as `document_id`)."""
    documents = await service.document_indexing(document_id)
    return DocumentIndexingListSchema(
        documents=[DocumentIndexingSchema.from_domain(d) for d in documents.values()]
    )


@router.post("/knowledge/reindex", status_code=202)
async def reindex_all(body: ReindexRequest, service: KnowledgeServiceDep) -> Response:
    await service.reindex_all(rebuild=body.rebuild)
    return Response(status_code=202)


@router.post("/documents/{document_id}/reindex", status_code=202)
async def reindex_document(
    document_id: DocumentId, service: KnowledgeServiceDep, documents: DocumentServiceDep
) -> Response:
    await documents.get(document_id)  # 404 for unknown documents
    await service.reindex_document(document_id)
    return Response(status_code=202)


@router.get("/embeddings/model")
async def embedding_model(service: KnowledgeServiceDep) -> EmbeddingModelSchema:
    return EmbeddingModelSchema.from_domain(await service.model_status())


@router.post("/embeddings/model/download", status_code=202)
async def download_embedding_model(service: KnowledgeServiceDep) -> EmbeddingModelSchema:
    """Start installing the configured embedding model through the AI runtime."""
    service.download_model()
    return EmbeddingModelSchema.from_domain(await service.model_status())
