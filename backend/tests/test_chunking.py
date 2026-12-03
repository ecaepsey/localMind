import hashlib
import itertools

import pytest

from localmind.core.tokens import count_tokens
from localmind.modules.documents.chunking import Chunk, ChunkingConfig, chunk_document
from localmind.modules.documents.extraction import Block, ExtractedDocument, extract

CONFIG = ChunkingConfig(target_tokens=100, overlap_tokens=30, max_tokens=130)


def sentence(i: int) -> str:
    return f"Sentence number {i} explains the setting LOCALMIND_PORT_{i} in detail."


def paragraph(start: int, count: int) -> str:
    return " ".join(sentence(i) for i in range(start, start + count))


def doc(*blocks: Block) -> ExtractedDocument:
    return ExtractedDocument(blocks)


def test_empty_input_gives_no_chunks() -> None:
    assert chunk_document(doc(), CONFIG) == []
    assert chunk_document(doc(Block("paragraph", "  \n ")), CONFIG) == []


def test_small_document_is_one_chunk() -> None:
    chunks = chunk_document(
        doc(Block("heading", "# Title", ("Title",)), Block("paragraph", "Body.", ("Title",))),
        CONFIG,
    )
    assert chunks == [
        Chunk(0, "# Title\n\nBody.", count_tokens("# Title\n\nBody."), None, None, ("Title",))
    ]
    assert chunks[0].section_title == "Title"
    assert chunks[0].content_checksum == hashlib.sha256(b"# Title\n\nBody.").hexdigest()


def long_document() -> ExtractedDocument:
    return doc(*(Block("paragraph", paragraph(i * 3, 3), page=i // 4 + 1) for i in range(40)))


def test_chunk_size_limits() -> None:
    chunks = chunk_document(long_document(), CONFIG)
    assert len(chunks) > 5
    assert [c.index for c in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert chunk.token_count == count_tokens(chunk.content)
        assert 0 < chunk.token_count <= CONFIG.max_tokens


def test_whole_paragraphs_are_packed_and_never_split_when_they_fit() -> None:
    blocks = long_document().blocks
    for chunk in chunk_document(long_document(), CONFIG):
        body = chunk.content.split("\n\n")
        # Every part after the optional overlap is a complete source paragraph.
        assert all(part in {b.text for b in blocks} for part in body[1:])


def test_chunk_overlap() -> None:
    chunks = chunk_document(long_document(), CONFIG)
    for previous, chunk in itertools.pairwise(chunks):
        overlap = chunk.content.split("\n\n")[0]
        assert previous.content.endswith(overlap)
        assert count_tokens(overlap) <= CONFIG.overlap_tokens
        assert overlap.startswith("Sentence")  # whole sentences


def test_no_overlap_when_disabled() -> None:
    config = ChunkingConfig(target_tokens=100, overlap_tokens=0, max_tokens=100)
    chunks = chunk_document(long_document(), config)
    joined = "\n\n".join(c.content for c in chunks)
    assert joined == "\n\n".join(b.text for b in long_document().blocks)


def test_page_metadata() -> None:
    chunks = chunk_document(long_document(), CONFIG)
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 10
    assert all(c.page_start is not None and c.page_end is not None for c in chunks)
    assert all(c.page_start <= c.page_end for c in chunks)  # type: ignore[operator]
    assert any(c.page_start != c.page_end for c in chunks)


def test_sections_are_never_mixed_and_overlap_stays_in_section() -> None:
    markdown = "\n\n".join(
        [
            "# Guide",
            paragraph(0, 2),
            "## Install",
            paragraph(10, 12),
            "## Настройка",
            "Короткий раздел о настройке.",
        ]
    )
    chunks = chunk_document(extract(markdown.encode(), "markdown"), CONFIG)
    assert chunks[0].section_path == ("Guide",)
    assert chunks[-1].section_path == ("Guide", "Настройка")
    assert chunks[-1].section_title == "Настройка"
    assert chunks[-1].content == "## Настройка\n\nКороткий раздел о настройке."
    install = [c for c in chunks if c.section_title == "Install"]
    assert len(install) >= 2
    assert install[0].content.startswith("## Install")


def test_deterministic_output() -> None:
    assert chunk_document(long_document(), CONFIG) == chunk_document(long_document(), CONFIG)


def test_oversized_paragraph_is_split_at_sentences() -> None:
    text = paragraph(0, 60)
    chunks = chunk_document(doc(Block("paragraph", text)), CONFIG)
    assert len(chunks) > 3
    for chunk in chunks:
        assert chunk.token_count <= CONFIG.max_tokens
        assert chunk.content.endswith("in detail.")
    # Without the overlap, the chunks reassemble the paragraph exactly.
    rebuilt = [chunks[0].content] + [c.content.split("\n\n", 1)[1] for c in chunks[1:]]
    assert " ".join(rebuilt) == text


def test_oversized_sentence_is_split_at_words_and_huge_word_at_characters() -> None:
    words = " ".join(f"word{i}" for i in range(400))
    blob = "A" * 3000
    for text in (words, blob):
        chunks = chunk_document(doc(Block("paragraph", text)), CONFIG)
        assert len(chunks) > 1
        assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    blob_chunks = chunk_document(doc(Block("paragraph", blob)), CONFIG)
    assert "".join(c.content.split("\n\n")[-1] for c in blob_chunks) == blob


def test_oversized_code_block_is_split_at_lines_and_keeps_fences() -> None:
    lines = [f"    config.set('key_{i}', value_{i})  # step {i}" for i in range(80)]
    code = "```python\n" + "\n".join(lines) + "\n```"
    chunks = chunk_document(doc(Block("code", code, ("API",))), CONFIG)
    assert len(chunks) > 2
    for chunk in chunks:
        assert chunk.token_count <= CONFIG.max_tokens
        assert chunk.content.startswith("```python\n")
        assert chunk.content.endswith("\n```")
    inner = [line for c in chunks for line in c.content.split("\n")[1:-1]]
    assert inner == lines  # no line broken, none repeated (no overlap inside code)


def test_overlap_dropped_when_it_would_exceed_max() -> None:
    config = ChunkingConfig(target_tokens=100, overlap_tokens=50, max_tokens=100)
    chunks = chunk_document(doc(Block("paragraph", paragraph(0, 40))), config)
    assert all(c.token_count <= 100 for c in chunks)


def test_russian_text_is_sized_by_its_denser_tokens() -> None:
    text = " ".join("Сервер вернул ошибку подключения." for _ in range(100))
    chunks = chunk_document(doc(Block("paragraph", text)), CONFIG)
    assert all(c.token_count <= CONFIG.max_tokens for c in chunks)
    assert len(chunks) > len(chunk_document(doc(Block("paragraph", "x" * len(text))), CONFIG))


@pytest.mark.parametrize(("target", "overlap", "maximum"), [(100, 100, 200), (300, 0, 200)])
def test_invalid_config_rejected(target: int, overlap: int, maximum: int) -> None:
    with pytest.raises(ValueError):
        ChunkingConfig(target, overlap, maximum)


def test_config_fingerprint() -> None:
    assert ChunkingConfig().to_json() == (
        '{"max_tokens": 512, "overlap_tokens": 50, "target_tokens": 400, "version": 2}'
    )


def test_heading_without_text_leads_into_the_next_section() -> None:
    markdown = "# Guide\n\n## Install\n\nRun it.\n\n## Empty\n"
    chunks = chunk_document(extract(markdown.encode(), "markdown"), CONFIG)
    assert [(c.content, c.section_path) for c in chunks] == [
        ("# Guide\n\n## Install\n\nRun it.", ("Guide", "Install")),
        ("## Empty", ("Guide", "Empty")),
    ]


def test_split_parts_and_overlap_are_exact_slices_of_the_text() -> None:
    text = " ".join(
        f"Step {i}: verify with curl http://127.0.0.\n1:{8000 + i}/status. Ошибка E-{i}.\n"
        for i in range(40)
    )
    chunks = chunk_document(doc(Block("paragraph", text)), CONFIG)
    assert len(chunks) > 3
    for chunk in chunks:
        for part in chunk.content.split("\n\n"):
            assert part in text
    # A wrapped address is never cut at its dot: no part starts with the remainder "1:80…".
    assert not any(part.startswith("1:") for c in chunks for part in c.content.split("\n\n"))
