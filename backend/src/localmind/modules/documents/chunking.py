"""Splits extracted documents into chunks for retrieval, independently of any AI provider.

Algorithm (deterministic for identical input and configuration):
1. Each block is kept whole when it fits `target_tokens`. A larger block is split at the
   coarsest boundary that works: sentences, then lines, then words, then characters. Code is
   split at lines only, and each part is wrapped in the block's opening and closing fence.
2. Consecutive pieces are packed into a chunk up to `target_tokens`, joined by blank lines.
   A chunk never spans two sections, so every chunk has one section path for citations;
   headings with no text of their own are kept with the section that follows them.
3. A chunk that continues a section starts with up to `overlap_tokens` from the end of the
   previous chunk (whole sentences where possible; never from code). Overlap is dropped
   when it would push the chunk past `max_tokens`, which is therefore never exceeded.

Token counts use the conservative estimate in core/tokens.py.
"""

import hashlib
import itertools
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from localmind.core.tokens import count_tokens
from localmind.modules.documents.extraction import Block, BlockKind, ExtractedDocument

# Whitespace after sentence-ending punctuation, before what looks like a new sentence (an
# optional opening quote or bracket, then a Latin or Cyrillic capital letter). Wrapped
# identifiers such as "127.0.0.\n1" are therefore not split.
_SENTENCE_BREAK = re.compile(r"(?<=[.!?…])\s+(?=[\"'«“(\[]?[A-Z\u0410-\u042f\u0401])")
_LINE_BREAK = re.compile(r"\n")
_WORD_BREAK = re.compile(r"\s+")
_BLOCK_SEPARATOR = "\n\n"


@dataclass(frozen=True, slots=True)
class ChunkingConfig:
    target_tokens: int = 400
    overlap_tokens: int = 50
    max_tokens: int = 512

    def __post_init__(self) -> None:
        if not 0 <= self.overlap_tokens < self.target_tokens <= self.max_tokens:
            raise ValueError("Requires 0 <= overlap_tokens < target_tokens <= max_tokens")

    def to_json(self) -> str:
        """Stored with each document, so outdated chunks can be detected later. Version 2:
        token counting recalibrated in Phase 5 (core/tokens.py)."""
        return json.dumps({"version": 2, **asdict(self)}, sort_keys=True)


@dataclass(frozen=True, slots=True)
class Chunk:
    index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section_path: tuple[str, ...]

    @property
    def section_title(self) -> str | None:
        return self.section_path[-1] if self.section_path else None

    @property
    def content_checksum(self) -> str:
        return hashlib.sha256(self.content.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class _Piece:
    text: str
    kind: BlockKind
    page: int | None
    section_path: tuple[str, ...]


def chunk_document(document: ExtractedDocument, config: ChunkingConfig) -> list[Chunk]:
    pieces = [
        piece
        for block in document.blocks
        if block.text.strip()
        for piece in _split_block(block, config.target_tokens)
    ]
    groups: list[list[_Piece]] = []
    for piece in pieces:
        current = groups[-1] if groups else None
        if (
            current is not None
            and (
                current[-1].section_path == piece.section_path
                # Headings with no text of their own lead into the next section.
                or all(p.kind == "heading" for p in current)
            )
            and _tokens([*current, piece]) <= config.target_tokens
        ):
            current.append(piece)
        else:
            groups.append([piece])

    chunks: list[Chunk] = []
    previous: list[_Piece] | None = None
    for group in groups:
        parts = group
        if previous is not None and previous[-1].section_path == group[0].section_path:
            overlap = _overlap(previous[-1], config.overlap_tokens)
            if overlap is not None and _tokens([overlap, *group]) <= config.max_tokens:
                parts = [overlap, *group]
        content = _BLOCK_SEPARATOR.join(p.text for p in parts)
        pages = [p.page for p in parts if p.page is not None]
        chunks.append(
            Chunk(
                index=len(chunks),
                content=content,
                token_count=count_tokens(content),
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
                section_path=group[-1].section_path,
            )
        )
        previous = group
    return chunks


def _tokens(pieces: Sequence[_Piece]) -> int:
    return count_tokens(_BLOCK_SEPARATOR.join(p.text for p in pieces))


def _split_block(block: Block, limit: int) -> list[_Piece]:
    def piece(text: str) -> _Piece:
        return _Piece(text, block.kind, block.page, block.section_path)

    text = block.text.strip("\n")
    if count_tokens(text) <= limit:
        return [piece(text)]
    if block.kind == "code":
        return [piece(part) for part in _split_code(text, limit)]
    return [piece(part) for part in _split_prose(text, limit)]


def _split_prose(text: str, limit: int) -> list[str]:
    """Sentences, then lines, then words, then characters; units packed up to `limit`.

    Sentences come first because PDF lines are visual wraps that can fall inside an
    identifier; lists without sentence punctuation still split at their lines.

    Units keep the whitespace that followed them, so packed parts are exact slices of the
    original text (only trimmed at their ends).
    """
    return [
        part.strip() for part in _split(text, limit, [_SENTENCE_BREAK, _LINE_BREAK, _WORD_BREAK])
    ]


def _units(text: str, boundary: re.Pattern[str]) -> list[str]:
    """`text` cut after each boundary match; the pieces concatenate back to `text`."""
    ends = [m.end() for m in boundary.finditer(text)]
    return [
        text[start:end] for start, end in itertools.pairwise([0, *ends, len(text)]) if start < end
    ]


def _split(text: str, limit: int, boundaries: list[re.Pattern[str]]) -> list[str]:
    if count_tokens(text.strip()) <= limit:
        return [text]
    if not boundaries:
        return _split_characters(text, limit)
    units = _units(text, boundaries[0])
    if len(units) <= 1:
        return _split(text, limit, boundaries[1:])
    parts: list[str] = []
    for unit in units:
        for sub in _split(unit, limit, boundaries[1:]):
            if parts and count_tokens((parts[-1] + sub).strip()) <= limit:
                parts[-1] += sub
            else:
                parts.append(sub)
    return parts


def _split_characters(text: str, limit: int) -> list[str]:
    """Last resort for one enormous word (for example a base64 blob)."""
    parts: list[str] = []
    start = 0
    while start < len(text):
        # The longest slice that fits, by binary search; at least one character.
        low, high = start + 1, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if count_tokens(text[start:middle]) <= limit:
                low = middle
            else:
                high = middle - 1
        parts.append(text[start:low])
        start = low
    return parts


def _split_code(text: str, limit: int) -> list[str]:
    lines = text.split("\n")
    opener, closer = "", ""
    if len(lines) >= 2 and lines[0].lstrip().startswith(("```", "~~~")):
        opener = lines.pop(0)
        if lines and lines[-1].strip() and set(lines[-1].strip()) <= {"`", "~"}:
            closer = lines.pop()
        else:
            closer = opener.strip()[:3]
    wrapper = count_tokens(f"{opener}\n\n{closer}") if opener else 0
    budget = max(1, limit - wrapper)
    parts: list[str] = []
    for line in lines:
        for sub in _split_characters(line, budget) if count_tokens(line) > budget else [line]:
            if parts and count_tokens(parts[-1] + "\n" + sub) <= budget:
                parts[-1] = parts[-1] + "\n" + sub
            else:
                parts.append(sub)
    if not opener:
        return parts
    return [f"{opener}\n{part}\n{closer}" for part in parts]


def _overlap(piece: _Piece, limit: int) -> _Piece | None:
    """The end of `piece`, up to `limit` tokens: whole sentences if possible, else words.
    Always an exact slice of the original text."""
    if limit <= 0 or piece.kind != "paragraph":
        return None
    text = piece.text
    for boundary in (_SENTENCE_BREAK, _WORD_BREAK):
        starts = [0, *(m.end() for m in boundary.finditer(text))]
        fitting = [start for start in starts if count_tokens(text[start:]) <= limit]
        if fitting and text[min(fitting) :].strip():
            tail = text[min(fitting) :].strip()
            return _Piece(tail, piece.kind, piece.page, piece.section_path)
    return None
