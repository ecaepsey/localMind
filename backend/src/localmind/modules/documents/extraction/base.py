from dataclasses import dataclass
from typing import Literal

BlockKind = Literal["heading", "paragraph", "code"]


@dataclass(frozen=True, slots=True)
class Block:
    """A unit of extracted text that chunking prefers not to split."""

    kind: BlockKind
    text: str
    # Headings enclosing this block, outermost first; a heading block includes itself.
    section_path: tuple[str, ...] = ()
    # 1-based page number for paged formats (PDF).
    page: int | None = None


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    blocks: tuple[Block, ...]
    page_count: int | None = None


class ExtractionError(Exception):
    """The document cannot be processed. `code` is stable and shown to users translated."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def empty_document_error() -> ExtractionError:
    return ExtractionError("document_empty", "The document contains no text.")
