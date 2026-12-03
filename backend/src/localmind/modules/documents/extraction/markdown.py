"""Markdown extraction: headings define the section path; fenced code blocks stay whole.

A small line-based reader (a subset of CommonMark) rather than a Markdown library: only block
structure matters here, and the text is kept exactly as written so identifiers survive.
"""

import re

from localmind.modules.documents.extraction.base import (
    Block,
    ExtractedDocument,
    empty_document_error,
)
from localmind.modules.documents.extraction.text import decode_text

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_ATX_CLOSING = re.compile(r"(?:^|[ \t]+)#+$")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_LIST_ITEM = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")


def extract_markdown(data: bytes) -> ExtractedDocument:
    lines = decode_text(data).split("\n")
    blocks: list[Block] = []
    sections: list[tuple[int, str]] = []
    paragraph: list[str] = []

    def path() -> tuple[str, ...]:
        return tuple(title for _, title in sections)

    def flush() -> None:
        text = "\n".join(paragraph).strip("\n")
        if text.strip():
            blocks.append(Block("paragraph", text, path()))
        paragraph.clear()

    def heading(level: int, title: str, text: str) -> None:
        nonlocal sections
        sections = [s for s in sections if s[0] < level]
        if title:
            sections.append((level, title))
        blocks.append(Block("heading", text, path()))

    i = 0
    setext: re.Match[str] | None = None
    while i < len(lines):
        line = lines[i].rstrip()
        if fence := _FENCE.match(line):
            flush()
            marker = fence.group(1)
            code = [line]
            i += 1
            while i < len(lines):
                code.append(lines[i].rstrip())
                closing = lines[i].strip()
                i += 1
                if closing.startswith(marker[0] * len(marker)) and not closing.strip(marker[0]):
                    break
            blocks.append(Block("code", "\n".join(code), path()))
            continue
        if atx := _ATX.match(line):
            flush()
            title = _ATX_CLOSING.sub("", atx.group(2) or "").strip()
            heading(len(atx.group(1)), title, line.strip())
        elif (setext := _SETEXT.match(line)) and paragraph and not _LIST_ITEM.match(paragraph[-1]):
            title = " ".join(part.strip() for part in paragraph)
            text = "\n".join([*paragraph, line]).strip()
            paragraph.clear()
            heading(1 if setext.group(1)[0] == "=" else 2, title, text)
        elif not line.strip() or (setext and setext.group(1)[0] == "-" and not paragraph):
            # A blank line, or a thematic break ("---") that does not underline a heading.
            flush()
        else:
            paragraph.append(line)
        i += 1
    flush()

    if not blocks:
        raise empty_document_error()
    return ExtractedDocument(tuple(blocks))
