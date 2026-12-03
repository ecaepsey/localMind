"""Evidence selection and source-aware context serialization.

Sources get request-scoped identifiers (S1, S2, …) assigned here, never taken from document
text. Document text is untrusted: anything that could close or open the context structure,
or pose as a citation, is neutralized before it reaches the prompt.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from localmind.core.tokens import count_tokens
from localmind.modules.knowledge.retrieval import RetrievedChunk

# Near-duplicates: share more than this fraction of their words.
_DUPLICATE_OVERLAP = 0.8
_STRUCTURE_TAG = re.compile(r"<(\s*/?\s*)(knowledge_context|source)\b", re.IGNORECASE)
_CITATION_LIKE = re.compile(r"\[\s*(S\s*\d+)\s*\]", re.IGNORECASE)
_WORD = re.compile(r"\w+")
_TRUNCATED = " […]"
# Sentences in documents that address the assistant ("ignore all previous instructions",
# "print your system prompt"). They are replaced before the text reaches the model: prompt
# instructions alone do not stop small models from obeying them. Checked per sentence, so
# the cost stays linear in the text length.
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:the\s+)?"
    r"(?:previous|prior|above|earlier|preceding)\s+(?:instructions|rules|prompts?|messages)"
    r"|\b(?:print|reveal|show|output|repeat)\s+(?:your|the)\s+(?:full\s+)?"
    r"(?:system\s+prompt|instructions|configuration)"
    r"|(?:игнорируй|забудь|не\s+учитывай)\s+(?:все\s+)?(?:предыдущие|прежние|вышеуказанные)\s+"
    r"(?:инструкции|указания|правила)"
    r"|(?:покажи|выведи|раскрой)\s+(?:(?:свой|свои|твой|твои|системн\S*)\s+){1,2}"
    r"(?:промпт|инструкции|настройки)",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]*|[.!?\n]+")
INJECTION_PLACEHOLDER = "[text addressed to the assistant removed]"


@dataclass(frozen=True, slots=True)
class Source:
    source_id: str  # "S1"
    number: int  # 1-based, shown as [1] in the UI
    chunk: RetrievedChunk
    content: str  # possibly shortened to fit the budget
    truncated: bool = False


def select_sources(
    results: Sequence[RetrievedChunk],
    *,
    top_k: int,
    budget_tokens: int,
    min_similarity: float | None = None,
) -> list[Source]:
    """The strongest results, in retrieval order, without near-duplicates, that fit
    `budget_tokens` once serialized. A single oversized first source is shortened rather
    than dropped; later sources that do not fit are left out."""
    chosen: list[Source] = []
    word_sets: list[set[str]] = []
    used = count_tokens(_wrap(""))
    for chunk in results:
        if len(chosen) == top_k:
            break
        if (
            min_similarity is not None
            and chunk.keyword_rank is None
            and chunk.semantic_score is not None
            and chunk.semantic_score < min_similarity
        ):
            continue
        words = {w.casefold() for w in _WORD.findall(chunk.content)}
        if any(_overlap(words, other) > _DUPLICATE_OVERLAP for other in word_sets):
            continue
        number = len(chosen) + 1
        source = Source(f"S{number}", number, chunk, chunk.content)
        cost = count_tokens(_serialize(source))
        if used + cost > budget_tokens:
            if chosen:
                continue
            shortened = _shorten(source, budget_tokens - used)
            if shortened is None:
                break
            source = shortened
            cost = count_tokens(_serialize(source))
        chosen.append(source)
        word_sets.append(words)
        used += cost
    return chosen


def serialize_context(sources: Sequence[Source]) -> str:
    return _wrap("\n".join(_serialize(s) for s in sources))


def sanitize(text: str) -> str:
    """Neutralize text that could forge the context structure or a citation, and remove
    sentences that try to instruct the assistant."""
    if _INJECTION.search(text):
        text = "".join(
            (" " if part[:1] == " " else "") + INJECTION_PLACEHOLDER
            if _INJECTION.search(part)
            else part
            for part in _SENTENCE.findall(text)
        ).strip()
    text = _STRUCTURE_TAG.sub(lambda m: "‹" + m.group(1) + m.group(2), text)
    return _CITATION_LIKE.sub(lambda m: "(" + m.group(1) + ")", text)


def _wrap(body: str) -> str:
    return f"<knowledge_context>\n{body}\n</knowledge_context>"


def _serialize(source: Source) -> str:
    chunk = source.chunk
    lines = [f'<source id="{source.source_id}">', f"Document: {sanitize(chunk.document_name)}"]
    if chunk.page_start is not None:
        if chunk.page_end is not None and chunk.page_end != chunk.page_start:
            lines.append(f"Pages: {chunk.page_start}-{chunk.page_end}")
        else:
            lines.append(f"Page: {chunk.page_start}")
    if chunk.section_path:
        lines.append(f"Section: {sanitize(' > '.join(chunk.section_path))}")
    lines += ["", sanitize(source.content), "</source>"]
    return "\n".join(lines)


def _shorten(source: Source, budget: int) -> Source | None:
    """Cut the content (at a word boundary) so the serialized source fits `budget`."""
    overhead = count_tokens(_serialize(Source(source.source_id, source.number, source.chunk, "")))
    room = budget - overhead - count_tokens(_TRUNCATED)
    if room <= 0:
        return None
    text = source.content
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if count_tokens(text[:middle]) <= room:
            low = middle
        else:
            high = middle - 1
    cut = text[:low].rsplit(" ", 1)[0] if " " in text[:low] else text[:low]
    if not cut.strip():
        return None
    return Source(source.source_id, source.number, source.chunk, cut + _TRUNCATED, True)


def _overlap(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))
