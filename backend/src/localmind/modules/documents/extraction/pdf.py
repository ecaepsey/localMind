"""PDF extraction with PDFium (pypdfium2): page numbers kept, sections from the bookmarks.

PDFs carry no paragraph structure, only positioned lines. Paragraph ends are inferred from
extra vertical space between lines and from short lines that end a sentence. Sections come from the
document outline (bookmarks): a bookmark's title found as a line on its target page starts the
section there; otherwise the section starts at the top of that page.
"""

import itertools
import re
import unicodedata
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from localmind.modules.documents.extraction.base import (
    Block,
    ExtractedDocument,
    ExtractionError,
    empty_document_error,
)

# PDFium error codes (fpdfview.h).
_PASSWORD_ERRORS = {pdfium_c.FPDF_ERR_PASSWORD, pdfium_c.FPDF_ERR_SECURITY}
_MAX_TOC_DEPTH = 6
# A line shorter than this share of the page's longest line may end a paragraph.
_SHORT_LINE_RATIO = 0.7
# Line spacing larger than this multiple of the page's usual spacing separates paragraphs.
_GAP_RATIO = 1.4
_SENTENCE_END = (".", "!", "?", ":", ";", "…")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class _Bookmark:
    level: int
    title: str
    page_index: int


def extract_pdf(data: bytes) -> ExtractedDocument:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        if exc.err_code in _PASSWORD_ERRORS:
            raise ExtractionError(
                "pdf_encrypted",
                "The PDF is password-protected. Remove the password and upload it again.",
            ) from exc
        raise ExtractionError("pdf_corrupted", "The PDF file is damaged or invalid.") from exc
    try:
        page_count = len(pdf)
        bookmarks = _bookmarks(pdf, page_count)
        blocks: list[Block] = []
        sections: list[tuple[int, str]] = []
        image_only_pages = 0
        for index in range(page_count):
            lines, has_images = _page_lines(pdf, index)
            if not lines:
                image_only_pages += has_images
            page_marks = [b for b in bookmarks if b.page_index == index]
            blocks.extend(_page_blocks(lines, index + 1, page_marks, sections))
    except pdfium.PdfiumError as exc:
        raise ExtractionError("pdf_corrupted", "The PDF file is damaged or invalid.") from exc
    finally:
        pdf.close()

    if not any(block.kind != "heading" for block in blocks):
        if image_only_pages:
            raise ExtractionError(
                "ocr_required",
                "The PDF contains only scanned images, without a text layer. Scanned documents "
                "are not supported yet; upload a PDF with selectable text.",
            )
        raise empty_document_error()
    return ExtractedDocument(tuple(blocks), page_count=page_count)


def _bookmarks(pdf: pdfium.PdfDocument, page_count: int) -> list[_Bookmark]:
    found = []
    for item in pdf.get_toc(max_depth=_MAX_TOC_DEPTH):
        dest = item.get_dest()
        index = dest.get_index() if dest is not None else None
        title = _SPACES.sub(" ", item.get_title() or "").strip()
        if title and index is not None and 0 <= index < page_count:
            found.append(_Bookmark(item.level, title, index))
    # Outlines are usually in page order already; a stable sort keeps the tree order per page.
    return sorted(found, key=lambda b: b.page_index)


@dataclass(frozen=True, slots=True)
class _Line:
    text: str
    # Bottom of the line's first character, in PDF points (y grows upwards); close to the
    # baseline, so the distance between lines is the line spacing.
    bottom: float


def _page_lines(pdf: pdfium.PdfDocument, index: int) -> tuple[list[_Line], bool]:
    page = pdf[index]
    try:
        textpage = page.get_textpage()
        try:
            lines = _lines_with_positions(textpage)
        finally:
            textpage.close()
        has_images = any(
            obj.type == pdfium_c.FPDF_PAGEOBJ_IMAGE for obj in page.get_objects(max_depth=2)
        )
    finally:
        page.close()
    return lines, has_images


def _lines_with_positions(textpage: pdfium.PdfTextPage) -> list[_Line]:
    """Text lines with positions. PDFium's text has no empty lines, so blank space between
    paragraphs is only visible from where the lines are placed."""
    raw = textpage.get_text_range()
    count = textpage.count_chars()
    lines: list[_Line] = []
    offset = 0
    for part in raw.split("\r\n"):
        start = offset + (len(part) - len(part.lstrip()))
        offset += len(part) + 2
        text = _clean_line(part)
        if not text.strip():
            continue
        bottom = textpage.get_charbox(start)[1] if start < count else 0.0
        lines.append(_Line(text, bottom))
    return lines


def _clean_line(text: str) -> str:
    # PDFium marks a hyphen at a line break with U+FFFE and joins the lines. Drop it inside
    # an ordinary word ("para-graph"); keep a real hyphen elsewhere ("ERR-1024").
    text = re.sub(r"(?<=[^\W\d_])\ufffe(?=[^\W\d_])", "", text).replace("\ufffe", "-")
    text = unicodedata.normalize("NFC", text.replace("\r", "").replace("\n", " "))
    return _CONTROL.sub("", text).replace("\x02", "").rstrip()


def _paragraph_breaks(lines: list[_Line]) -> list[bool]:
    """Whether a paragraph ends after each line.

    A paragraph ends where the next line is clearly further down than the usual line spacing
    (a blank line or paragraph spacing), where the text moves up (a new column), or where a
    line stops well short of the longest line and ends a sentence.
    """
    steps = [line.bottom - following.bottom for line, following in itertools.pairwise(lines)]
    # The lower quartile, not the median: in lists of short paragraphs, half of all steps
    # can be paragraph breaks.
    usual = sorted(step for step in steps if step > 0)
    spacing = usual[len(usual) // 4] if usual else 0.0
    longest = max((len(line.text.strip()) for line in lines), default=0)
    breaks = []
    for i, line in enumerate(lines):
        stripped = line.text.strip()
        short_end = len(stripped) < longest * _SHORT_LINE_RATIO and stripped.endswith(_SENTENCE_END)
        step = steps[i] if i < len(steps) else 0.0
        breaks.append(short_end or (spacing > 0 and (step > spacing * _GAP_RATIO or step < 0)))
    return breaks


def _page_blocks(
    lines: list[_Line],
    page: int,
    marks: list[_Bookmark],
    sections: list[tuple[int, str]],
) -> list[Block]:
    """Blocks for one page. `sections` is the running section stack, updated in place."""
    on_page = {_normalize(line.text) for line in lines}
    # Bookmarks whose title does not appear on the page start their section at the top.
    pending = []
    for bookmark in marks:
        if _normalize(bookmark.title) in on_page:
            pending.append(bookmark)
        else:
            _enter(sections, bookmark)

    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(Block("paragraph", "\n".join(paragraph), _path(sections), page))
            paragraph.clear()

    for line, ends_paragraph in zip(lines, _paragraph_breaks(lines), strict=True):
        key = _normalize(line.text)
        found = next((b for b in pending if _normalize(b.title) == key), None)
        if found is not None:
            flush()
            pending.remove(found)
            _enter(sections, found)
            blocks.append(Block("heading", line.text.strip(), _path(sections), page))
            continue
        paragraph.append(line.text)
        if ends_paragraph:
            flush()
    flush()
    return blocks


def _enter(sections: list[tuple[int, str]], mark: _Bookmark) -> None:
    sections[:] = [s for s in sections if s[0] < mark.level]
    sections.append((mark.level, mark.title))


def _path(sections: list[tuple[int, str]]) -> tuple[str, ...]:
    return tuple(title for _, title in sections)


def _normalize(text: str) -> str:
    return _SPACES.sub(" ", text).strip().casefold()
