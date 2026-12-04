import pytest

from localmind.modules.rag.citations import (
    citation_records,
    is_unsupported,
    process_citations,
    strip_citations,
    validate,
)
from localmind.modules.rag.context import select_sources
from tests.test_rag_context import chunk

SOURCES = select_sources(
    [
        chunk(1, "Error 502 means the host is down."),
        chunk(2, "Check the cable."),
        chunk(3, "x " * 400),
    ],
    top_k=5,
    budget_tokens=2000,
)


def test_valid_citations_in_order_with_repeats() -> None:
    result = process_citations("Host down [S2]. Cable [S1]. Again [S2].", SOURCES)
    assert result.cited == ["S2", "S1"]
    assert result.invalid == []
    assert result.text == "Host down [S2]. Cable [S1]. Again [S2]."


@pytest.mark.parametrize(
    ("text", "expected", "cited"),
    [
        ("A [S1, S2].", "A [S1][S2].", ["S1", "S2"]),
        ("A [S1; s2].", "A [S1][S2].", ["S1", "S2"]),
        ("A (S1).", "A [S1].", ["S1"]),
        ("A [ S 1 ][S1].", "A [S1][S1].", ["S1"]),
    ],
)
def test_citation_forms_are_normalized(text: str, expected: str, cited: list[str]) -> None:
    result = process_citations(text, SOURCES)
    assert (result.text, result.cited) == (expected, cited)


def test_fabricated_ids_are_removed_and_reported() -> None:
    result = process_citations("Policy X applies [S9]. Mixed [S1, S7].", SOURCES)
    assert result.text == "Policy X applies. Mixed [S1]."
    assert result.cited == ["S1"]
    assert result.invalid == ["S9", "S7"]


def test_ordinary_brackets_are_left_alone() -> None:
    text = "Use list[0] and see [step 3] (optional) [1]."
    assert process_citations(text, SOURCES).text == text


@pytest.mark.parametrize(
    ("text", "mode", "has_sources", "status"),
    [
        ("Host down [S1].", "knowledge_only", True, "supported"),
        ("Host down.", "knowledge_only", True, "uncited"),
        (
            "I couldn't find this in the company's knowledge base.",
            "knowledge_only",
            True,
            "insufficient",
        ),
        ("Я не нашёл этой информации в базе знаний.", "knowledge_only", True, "insufficient"),
        ("Hello!", "knowledge_only", False, "no_sources"),
        ("Anything.", "general", True, "general"),
        ("   ", "assisted", True, "empty"),
    ],
)
def test_validation(text: str, mode: str, has_sources: bool, status: str) -> None:
    result = process_citations(text, SOURCES)
    assert validate(text, result, mode=mode, has_sources=has_sources) == status  # type: ignore[arg-type]


def test_only_knowledge_only_mode_flags_unsupported_answers() -> None:
    assert is_unsupported("uncited", "knowledge_only")
    assert is_unsupported("no_sources", "knowledge_only")
    assert not is_unsupported("uncited", "assisted")
    assert not is_unsupported("insufficient", "knowledge_only")


def test_citation_records_come_from_retrieved_metadata() -> None:
    records = citation_records(SOURCES, ["S2"])
    assert [(r.source_id, r.position, r.cited) for r in records] == [
        ("S1", 1, False),
        ("S2", 2, True),
        ("S3", 3, False),
    ]
    first = records[0]
    assert (first.document_name, first.page_start, first.section_title) == (
        "guide.pdf",
        12,
        "Troubleshooting",
    )
    assert first.excerpt == "Error 502 means the host is down."
    assert records[2].excerpt is not None and len(records[2].excerpt) <= 602  # long text shortened


def test_history_drops_old_citation_markers() -> None:
    assert strip_citations("Host down [S1][S2]. Retry (S3).") == "Host down. Retry."


@pytest.mark.parametrize(
    "text",
    [
        "The price is not specified in the provided knowledge base.",
        "The policy is not explicitly mentioned in the provided knowledge context.",
        "Цена не указана в базе знаний.",
        "Эта информация не упоминается в документах.",
        "The provided context does not mention any payment providers.",
        "Информация о стоимости доставки не предоставлена в документах.",
        "Это внешняя информация, не содержащаяся в документах компании.",
    ],
)
def test_more_ways_of_saying_not_found(text: str) -> None:
    assert (
        validate(text, process_citations(text, SOURCES), mode="knowledge_only", has_sources=True)
        == "insufficient"
    )
