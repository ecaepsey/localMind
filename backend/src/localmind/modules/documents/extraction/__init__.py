"""Text extraction, independent of storage: bytes in, structured text out."""

from localmind.modules.documents.extraction.base import (
    Block,
    BlockKind,
    ExtractedDocument,
    ExtractionError,
)
from localmind.modules.documents.extraction.markdown import extract_markdown
from localmind.modules.documents.extraction.pdf import extract_pdf
from localmind.modules.documents.extraction.text import extract_text
from localmind.modules.documents.formats import DocumentFormat

__all__ = ["Block", "BlockKind", "ExtractedDocument", "ExtractionError", "extract"]


def extract(data: bytes, document_format: DocumentFormat) -> ExtractedDocument:
    if document_format == "pdf":
        return extract_pdf(data)
    if document_format == "markdown":
        return extract_markdown(data)
    return extract_text(data)
