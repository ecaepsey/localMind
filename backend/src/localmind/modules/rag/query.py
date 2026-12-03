"""Retrieval query preparation, including deterministic follow-up enrichment.

The current question is always the primary input and is not rewritten (whitespace aside),
so identifiers, error codes and endpoints survive. A follow-up ("what if it shows error
502?") is searched by meaning together with the previous user question, so it finds the
right topic; keyword search keeps using the current question alone, because it requires
every word to match. No model call is made.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

# A short question is likely to lean on the previous one.
_SHORT_QUESTION_WORDS = 6
_PREVIOUS_QUESTION_CHARS = 300
_WORD = re.compile(r"\w+")
_FOLLOW_UP_START = re.compile(
    r"^(and|also|what about|what if|how about|then|so|а|и|а если|а что|а как|тогда|ещё|еще)\b",
    re.IGNORECASE,
)
_REFERENCE_WORDS = frozenset(
    "it its this that these those they them their there same such "
    "он она оно они его её ее их это этот эта эти этого этой там тот та те такой такая "
    "тоже так".split()
)


@dataclass(frozen=True, slots=True)
class RetrievalQuery:
    # Searched by meaning: the question, plus the previous one for follow-ups.
    semantic: str
    # Searched by keywords: the current question only.
    keyword: str
    enriched: bool


def normalize(text: str) -> str:
    return " ".join(text.split())


def is_follow_up(question: str) -> bool:
    words = [w.casefold() for w in _WORD.findall(question)]
    return (
        len(words) <= _SHORT_QUESTION_WORDS
        or bool(_FOLLOW_UP_START.match(question.strip()))
        or any(w in _REFERENCE_WORDS for w in words)
    )


def retrieval_query(question: str, previous_questions: Sequence[str]) -> RetrievalQuery:
    """`previous_questions`: earlier user messages of the conversation, oldest first."""
    current = normalize(question)
    previous = normalize(previous_questions[-1]) if previous_questions else ""
    if not previous or not is_follow_up(current):
        return RetrievalQuery(current, current, enriched=False)
    context = previous[:_PREVIOUS_QUESTION_CHARS]
    return RetrievalQuery(f"{current} ({context})", current, enriched=True)
