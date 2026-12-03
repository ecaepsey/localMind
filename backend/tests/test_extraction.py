import pytest

from localmind.modules.documents.extraction import (
    Block,
    ExtractionError,
    extract,
)
from tests.pdf_builder import Bookmark, build_pdf


def error_code(data: bytes, fmt: str) -> str:
    with pytest.raises(ExtractionError) as exc_info:
        extract(data, fmt)  # type: ignore[arg-type]
    return exc_info.value.code


# Plain text


def test_text_paragraphs_split_on_blank_lines() -> None:
    doc = extract(b"First line\nsecond line\n\n  \n\nNext paragraph\r\n", "text")
    assert doc.blocks == (
        Block("paragraph", "First line\nsecond line"),
        Block("paragraph", "Next paragraph"),
    )
    assert doc.page_count is None


@pytest.mark.parametrize(
    "data",
    [
        "Ошибка E-1024 на сервере".encode(),
        b"\xef\xbb\xbf" + "Ошибка E-1024 на сервере".encode(),
        "Ошибка E-1024 на сервере".encode("utf-16"),
        "Ошибка E-1024 на сервере".encode("cp1251"),
    ],
    ids=["utf-8", "utf-8-bom", "utf-16", "cp1251"],
)
def test_text_encodings_including_russian(data: bytes) -> None:
    assert extract(data, "text").blocks[0].text == "Ошибка E-1024 на сервере"


def test_text_keeps_technical_identifiers_and_indentation() -> None:
    text = (
        "GET /api/v1/health -> 200\n    export LOCALMIND_PORT=8080\nERR_CONN_REFUSED (0x80070005)"
    )
    assert extract(text.encode(), "text").blocks[0].text == text


@pytest.mark.parametrize("data", [b"", b"   \n\n\t\n"])
def test_empty_text_is_rejected(data: bytes) -> None:
    assert error_code(data, "text") == "document_empty"


def test_binary_content_is_rejected_as_text() -> None:
    assert error_code(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "text") == "invalid_text"
    assert error_code(bytes(range(1, 32)) * 20, "markdown") == "invalid_text"


# Markdown

MARKDOWN = """# Руководство

Intro text.

## Installation

Run `make install`.

```bash
# not a heading
curl http://127.0.0.1:8080/api/v1/health
```

### Troubleshooting ###

Error E-42 means the port is busy.

## Configuration

Set LOCALMIND_PORT.
"""


def test_markdown_sections_and_blocks() -> None:
    blocks = extract(MARKDOWN.encode(), "markdown").blocks
    assert [(b.kind, b.section_path) for b in blocks] == [
        ("heading", ("Руководство",)),
        ("paragraph", ("Руководство",)),
        ("heading", ("Руководство", "Installation")),
        ("paragraph", ("Руководство", "Installation")),
        ("code", ("Руководство", "Installation")),
        ("heading", ("Руководство", "Installation", "Troubleshooting")),
        ("paragraph", ("Руководство", "Installation", "Troubleshooting")),
        ("heading", ("Руководство", "Configuration")),
        ("paragraph", ("Руководство", "Configuration")),
    ]
    assert blocks[0].text == "# Руководство"
    assert blocks[4].text == (
        "```bash\n# not a heading\ncurl http://127.0.0.1:8080/api/v1/health\n```"
    )


def test_markdown_setext_headings_and_thematic_break() -> None:
    blocks = extract(b"Title\n=====\n\nText\n\n---\n\nSub\n---\nMore", "markdown").blocks
    assert [(b.kind, b.text, b.section_path) for b in blocks] == [
        ("heading", "Title\n=====", ("Title",)),
        ("paragraph", "Text", ("Title",)),
        ("heading", "Sub\n---", ("Title", "Sub")),
        ("paragraph", "More", ("Title", "Sub")),
    ]


def test_markdown_list_followed_by_dashes_is_not_a_heading() -> None:
    blocks = extract(b"- item\n---\n", "markdown").blocks
    assert [b.kind for b in blocks] == ["paragraph"]


def test_markdown_unclosed_fence_runs_to_end_and_hash_without_space_is_text() -> None:
    blocks = extract(b"#hashtag\n\n~~~\n# code\n## still code", "markdown").blocks
    assert [(b.kind, b.text) for b in blocks] == [
        ("paragraph", "#hashtag"),
        ("code", "~~~\n# code\n## still code"),
    ]


def test_markdown_only_whitespace_is_empty() -> None:
    assert error_code(b"\n\n   \n", "markdown") == "document_empty"


# PDF

LONG = "This line is long enough to reach the right margin of the page text."


def test_pdf_pages_and_unicode() -> None:
    data = build_pdf([[LONG, "Ошибка E-1024: см. /api/v1/health"], ["Page two text."]])
    doc = extract(data, "pdf")
    assert doc.page_count == 2
    assert [(b.page, b.text) for b in doc.blocks] == [
        (1, f"{LONG}\nОшибка E-1024: см. /api/v1/health"),
        (2, "Page two text."),
    ]


def test_pdf_short_line_ending_a_sentence_ends_a_paragraph() -> None:
    data = build_pdf([[LONG, "Short end.", LONG, "No full stop", LONG]])
    texts = [b.text for b in extract(data, "pdf").blocks]
    assert texts == [f"{LONG}\nShort end.", f"{LONG}\nNo full stop\n{LONG}"]


def test_pdf_line_break_hyphens() -> None:
    data = build_pdf([["A wrapped para-", "graph and code ERR-", "1024 here."]])
    text = extract(data, "pdf").blocks[0].text
    assert "paragraph" in text
    assert "ERR-1024" in text


def test_pdf_bookmarks_give_sections() -> None:
    data = build_pdf(
        [
            ["Guide", "Intro text."],
            ["Installation", "Install steps.", "Network", "Open port 8080."],
            ["More network details."],
            ["Настройка", "Русский текст."],
        ],
        bookmarks=[
            Bookmark("Guide", 0, [Bookmark("Installation", 1, [Bookmark("Network", 1)])]),
            Bookmark("Настройка", 3),
        ],
    )
    blocks = extract(data, "pdf").blocks
    assert [(b.kind, b.text, b.section_path, b.page) for b in blocks] == [
        ("heading", "Guide", ("Guide",), 1),
        ("paragraph", "Intro text.", ("Guide",), 1),
        ("heading", "Installation", ("Guide", "Installation"), 2),
        ("paragraph", "Install steps.", ("Guide", "Installation"), 2),
        ("heading", "Network", ("Guide", "Installation", "Network"), 2),
        ("paragraph", "Open port 8080.", ("Guide", "Installation", "Network"), 2),
        ("paragraph", "More network details.", ("Guide", "Installation", "Network"), 3),
        ("heading", "Настройка", ("Настройка",), 4),
        ("paragraph", "Русский текст.", ("Настройка",), 4),
    ]


def test_pdf_bookmark_title_not_on_page_starts_section_at_top() -> None:
    data = build_pdf([["One."], ["Two."]], bookmarks=[Bookmark("Chapter 2", 1)])
    blocks = extract(data, "pdf").blocks
    assert [(b.text, b.section_path) for b in blocks] == [("One.", ()), ("Two.", ("Chapter 2",))]


def test_password_protected_pdf() -> None:
    data = build_pdf([["Secret."]], user_password="pw")
    assert error_code(data, "pdf") == "pdf_encrypted"


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.4\nthis is not really a pdf",
        build_pdf([["Some text."]])[:200],
        b"",
    ],
    ids=["garbage", "truncated", "empty-file"],
)
def test_corrupted_pdf(data: bytes) -> None:
    assert error_code(data, "pdf") == "pdf_corrupted"


def test_scanned_pdf_requires_ocr() -> None:
    assert error_code(build_pdf([None, None]), "pdf") == "ocr_required"


def test_pdf_without_text_or_images_is_empty() -> None:
    assert error_code(build_pdf([[], []]), "pdf") == "document_empty"


def test_pdf_with_some_scanned_pages_keeps_the_text_pages() -> None:
    doc = extract(build_pdf([None, ["Text page."]]), "pdf")
    assert [(b.page, b.text) for b in doc.blocks] == [(2, "Text page.")]


def test_pdf_blank_space_between_lines_separates_paragraphs() -> None:
    lines = [f"{LONG} {i}" for i in range(4)]
    data = build_pdf([[lines[0], lines[1], "", lines[2], "", "", lines[3]]])
    texts = [b.text for b in extract(data, "pdf").blocks]
    assert texts == [f"{lines[0]}\n{lines[1]}", lines[2], lines[3]]
