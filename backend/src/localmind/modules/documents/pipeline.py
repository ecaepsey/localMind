"""Extraction and chunking of one stored file, run in a separate process (see isolation.py).

Kept free of web, database and asyncio imports so the worker process starts quickly.
"""

from dataclasses import dataclass
from pathlib import Path

from localmind.modules.documents.chunking import Chunk, ChunkingConfig, chunk_document
from localmind.modules.documents.extraction import ExtractionError, extract
from localmind.modules.documents.formats import DocumentFormat

PREVIEW_CHARS = 2000


@dataclass(frozen=True, slots=True)
class ProcessedFile:
    chunks: list[Chunk]
    page_count: int | None
    text_preview: str


@dataclass(frozen=True, slots=True)
class ProcessingFailure:
    code: str
    message: str


def process_file(
    path: Path, document_format: DocumentFormat, config: ChunkingConfig
) -> ProcessedFile | ProcessingFailure:
    try:
        document = extract(path.read_bytes(), document_format)
    except ExtractionError as exc:
        return ProcessingFailure(exc.code, exc.message)
    chunks = chunk_document(document, config)
    if not chunks:
        return ProcessingFailure("document_empty", "The document contains no text.")
    preview = "\n\n".join(block.text for block in document.blocks)[:PREVIEW_CHARS]
    return ProcessedFile(chunks, document.page_count, preview)
