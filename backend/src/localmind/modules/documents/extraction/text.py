"""Plain-text decoding and extraction."""

import codecs
import re
import unicodedata

from localmind.modules.documents.extraction.base import (
    Block,
    ExtractedDocument,
    ExtractionError,
    empty_document_error,
)

# Control characters other than tab and newline; a few are tolerated, many mean binary data.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANK_LINES = re.compile(r"\n[ \t]*\n")


def decode_text(data: bytes) -> str:
    """Decode a text file: UTF-8 (BOM optional), UTF-16 with BOM, otherwise Windows-1251.

    Windows-1251 is the fallback because older Russian text files commonly use it; any byte
    sequence decodes, so binary content is rejected by its control characters instead.
    """
    try:
        if data.startswith(codecs.BOM_UTF8):
            text = data[len(codecs.BOM_UTF8) :].decode("utf-8")
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16")
        elif b"\x00" in data:
            raise _not_text()
        else:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = data.decode("cp1251", errors="replace")
    except UnicodeDecodeError as exc:
        raise _not_text() from exc
    if len(_CONTROL.findall(text)) > max(8, len(text) // 1000):
        raise _not_text()
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return unicodedata.normalize("NFC", _CONTROL.sub("", text))


def extract_text(data: bytes) -> ExtractedDocument:
    """Paragraphs separated by blank lines; line breaks and indentation inside are kept."""
    text = decode_text(data)
    blocks = tuple(
        Block("paragraph", paragraph)
        for part in _BLANK_LINES.split(text)
        if (paragraph := _clean_paragraph(part))
    )
    if not blocks:
        raise empty_document_error()
    return ExtractedDocument(blocks)


def _clean_paragraph(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.split("\n")).strip("\n")


def _not_text() -> ExtractionError:
    return ExtractionError("invalid_text", "The file is not a readable text document.")
