"""Supported document formats, recognised by file extension and confirmed by content."""

from dataclasses import dataclass
from typing import Literal

DocumentFormat = Literal["pdf", "markdown", "text"]


@dataclass(frozen=True, slots=True)
class FormatInfo:
    format: DocumentFormat
    mime_type: str
    extension: str  # used for the stored file name


FORMATS_BY_EXTENSION: dict[str, FormatInfo] = {
    ".pdf": FormatInfo("pdf", "application/pdf", ".pdf"),
    ".md": FormatInfo("markdown", "text/markdown", ".md"),
    ".markdown": FormatInfo("markdown", "text/markdown", ".md"),
    ".txt": FormatInfo("text", "text/plain", ".txt"),
}
FORMATS_BY_MIME_TYPE: dict[str, FormatInfo] = {
    info.mime_type: info for info in FORMATS_BY_EXTENSION.values()
}
