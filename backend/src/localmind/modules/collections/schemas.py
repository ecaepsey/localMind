"""API schemas for collections. Mirrored in frontend/src/api/types.ts."""

from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, StringConstraints

from localmind.modules.collections.models import Collection

COLLECTION_NAME_MAX = 100
COLLECTION_DESCRIPTION_MAX = 500


class CollectionSchema(BaseModel):
    id: str
    name: str
    description: str
    document_count: int
    ready_count: int
    assistant_count: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, c: Collection) -> Self:
        return cls(
            id=c.id,
            name=c.name,
            description=c.description,
            document_count=c.document_count,
            ready_count=c.ready_count,
            assistant_count=c.assistant_count,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )


class CollectionListSchema(BaseModel):
    items: list[CollectionSchema]


class CollectionInputSchema(BaseModel):
    """Create or rename a collection (full replacement)."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=COLLECTION_NAME_MAX)
    ]
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=COLLECTION_DESCRIPTION_MAX)
    ] = ""
