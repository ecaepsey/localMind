"""Citation processing and deterministic answer validation.

The model refers to sources by the ids it was given ([S1]). This module finds those
references, drops ids that were not supplied (fabricated or malformed), rewrites valid
groups in one canonical form ("[S1][S2]") for the UI, and builds citation records from the
retrieved chunks, which come from the database, never from the model's text.

A valid citation only proves the source was available to the model, not that it supports
the sentence; checking that would need another model call, which is not made.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from localmind.modules.assistant.models import KnowledgeMode
from localmind.modules.conversations.models import Citation
from localmind.modules.rag.context import Source

EXCERPT_CHARS = 600
# A bracketed or parenthesized group made only of source ids: [S1], [S1, S3], (S2), [s 4].
_GROUP = re.compile(r"[\[(]\s*(S\s*\d+(?:\s*[,;]\s*S\s*\d+)*)\s*[\])]", re.IGNORECASE)
_ID = re.compile(r"S\s*(\d+)", re.IGNORECASE)
# How answers say the knowledge base does not cover a question; a heuristic, used for display.
_NOT_FOUND = re.compile(
    r"(could ?n[o']t find|did not find|didn't find|no information|"
    r"(?:is |are )?not (?:explicitly )?(?:specified|mentioned|stated|provided|described|covered|"
    r"included|found)|not (?:in|covered by) the (?:company'?s )?(?:knowledge base|documents)|"
    r"(?:does|do) not (?:contain|mention|include|cover|provide)|"
    r"не наш[её]л|не удалось найти|нет (?:информации|сведений|данных)|отсутству|"
    r"не (?:указан|упомина|описан|приведен|приведён|предоставлен|содерж))",
    re.IGNORECASE,
)


def says_not_found(text: str) -> bool:
    """Whether the answer states that the knowledge base does not cover the question."""
    return bool(_NOT_FOUND.search(text))


ValidationStatus = Literal[
    "general",  # General mode: no knowledge check
    "supported",  # cites at least one supplied source
    "uncited",  # sources were supplied but none is cited
    "insufficient",  # the answer says the knowledge base does not cover the question
    "no_sources",  # nothing relevant was found; the answer could not cite anything
    "replaced",  # strict mode replaced an unsupported answer with the standard message
    "empty",
]


@dataclass(frozen=True, slots=True)
class CitationResult:
    text: str
    cited: list[str]  # valid ids, in order of first use
    invalid: list[str]  # ids the model used that were not supplied


def process_citations(text: str, sources: Sequence[Source]) -> CitationResult:
    valid_ids = {s.source_id for s in sources}
    cited: list[str] = []
    invalid: list[str] = []

    def rewrite(match: re.Match[str]) -> str:
        ids = [f"S{int(n)}" for n in _ID.findall(match.group(1))]
        kept = []
        for source_id in ids:
            if source_id in valid_ids:
                kept.append(source_id)
                if source_id not in cited:
                    cited.append(source_id)
            elif source_id not in invalid:
                invalid.append(source_id)
        return "".join(f"[{i}]" for i in dict.fromkeys(kept))

    cleaned = _GROUP.sub(rewrite, text)
    # Removing a fabricated reference can leave a space before punctuation.
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", cleaned)
    return CitationResult(cleaned, cited, invalid)


def validate(
    text: str,
    result: CitationResult,
    *,
    mode: KnowledgeMode,
    has_sources: bool,
) -> ValidationStatus:
    if not text.strip():
        return "empty"
    if mode == "general":
        return "general"
    if result.cited:
        return "supported"
    if not has_sources:
        return "no_sources"
    if says_not_found(text):
        return "insufficient"
    return "uncited"


def is_unsupported(status: ValidationStatus, mode: KnowledgeMode) -> bool:
    """Knowledge Only answers that state company facts without a supplied source."""
    return mode == "knowledge_only" and status in ("uncited", "no_sources")


def citation_records(sources: Sequence[Source], cited: Sequence[str]) -> list[Citation]:
    """Every supplied source, marked if cited, with metadata from the retrieved chunk."""
    cited_set = set(cited)
    return [
        Citation(
            source_id=s.source_id,
            position=s.number,
            cited=s.source_id in cited_set,
            document_id=s.chunk.document_id,
            chunk_id=s.chunk.chunk_id,
            document_name=s.chunk.document_name,
            page_start=s.chunk.page_start,
            page_end=s.chunk.page_end,
            section_title=s.chunk.section_title,
            section_path=s.chunk.section_path,
            excerpt=_excerpt(s.chunk.content),
            content_checksum=s.chunk.content_checksum or None,
        )
        for s in sources
    ]


def strip_citations(text: str) -> str:
    """Conversation history without citation markers (their ids belong to an old answer)."""
    return re.sub(r"[ \t]+([.,;:!?])", r"\1", _GROUP.sub("", text))


def _excerpt(content: str) -> str:
    if len(content) <= EXCERPT_CHARS:
        return content
    return content[:EXCERPT_CHARS].rsplit(" ", 1)[0] + " …"
