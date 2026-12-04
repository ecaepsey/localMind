from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Collection:
    """A named group of documents, such as "Technical documentation" (Phase 6). Assistants
    can be limited to collections; a document may belong to several."""

    id: str
    name: str
    description: str
    created_at: datetime
    updated_at: datetime
    document_count: int = 0
    # Documents of the collection that are processed and enabled.
    ready_count: int = 0
    # Assistants limited to this collection (assistants with all documents are not counted).
    assistant_count: int = 0
