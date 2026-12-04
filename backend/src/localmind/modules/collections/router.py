from typing import Annotated

from fastapi import APIRouter, Path, Response

from localmind.api.deps import CollectionRepositoryDep
from localmind.core.errors import AppError
from localmind.modules.collections.repository import DuplicateCollectionError
from localmind.modules.collections.schemas import (
    CollectionInputSchema,
    CollectionListSchema,
    CollectionSchema,
)

router = APIRouter(prefix="/collections", tags=["collections"])

CollectionId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]

# Plain `def` endpoints: FastAPI runs them in a thread pool, so blocking SQLite calls are fine.


@router.get("")
def list_collections(repo: CollectionRepositoryDep) -> CollectionListSchema:
    return CollectionListSchema(
        items=[CollectionSchema.from_domain(c) for c in repo.list_collections()]
    )


@router.post("", status_code=201)
def create_collection(
    body: CollectionInputSchema, repo: CollectionRepositoryDep
) -> CollectionSchema:
    try:
        return CollectionSchema.from_domain(repo.create(body.name, body.description))
    except DuplicateCollectionError:
        raise _duplicate(body.name) from None


@router.put("/{collection_id}")
def update_collection(
    collection_id: CollectionId, body: CollectionInputSchema, repo: CollectionRepositoryDep
) -> CollectionSchema:
    try:
        collection = repo.update(collection_id, body.name, body.description)
    except DuplicateCollectionError:
        raise _duplicate(body.name) from None
    if collection is None:
        raise _not_found()
    return CollectionSchema.from_domain(collection)


@router.delete("/{collection_id}", status_code=204)
def delete_collection(collection_id: CollectionId, repo: CollectionRepositoryDep) -> Response:
    """The documents stay; assistants limited to this collection lose access to them."""
    if not repo.delete(collection_id):
        raise _not_found()
    return Response(status_code=204)


def _duplicate(name: str) -> AppError:
    return AppError(
        "collection_exists", f"A collection named “{name}” already exists.", status_code=409
    )


def _not_found() -> AppError:
    return AppError("collection_not_found", "The collection does not exist.", status_code=404)
