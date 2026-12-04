"""Keyword search over chunks with SQLite FTS5 (`chunk_search`, kept in sync by triggers).

FTS5's `unicode61` tokenizer splits on punctuation, so an identifier such as
`ERR_CONNECTION_TIMEOUT`, `/api/v1/payments` or `DEVICE-X200` becomes several tokens. Each
query term is therefore sent as a quoted phrase: the tokens must appear together and in
order, which matches the identifier exactly. Terms are combined with OR and ranked by BM25.

The tokenizer has no Russian morphology ("ошибка" does not match "ошибки"), so longer
Cyrillic words are searched by their stem as a prefix ("ошиб"*).
"""

import re
import sqlite3
from collections.abc import Sequence
from typing import Literal

# Words, identifiers and paths: letters, digits and the punctuation that joins identifiers.
_TERM = re.compile(r"[\w][\w./:#@+\-]*[\w]|[\w]")
_IDENTIFIER_CHARS = re.compile(r"[\d_./:#@+\-]")
_CYRILLIC_WORD = re.compile(r"^[а-яё]+$")
_MAX_TERMS = 32
# Weights for the two indexed columns: chunk text, section headings.
_BM25_WEIGHTS = (1.0, 0.5)
_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it my of on or the to what "
    "when where which who why with you your "
    "а без в во вы где да для до если же за и из или как какой ли мне мой мы на не нет "
    "но о об от по под при про с со так то у чем что это я".split()
)


KeywordScope = Literal["any", "all", "identifiers"]


def is_identifier(term: str) -> bool:
    """A technical identifier rather than an ordinary word: it contains a digit or joining
    punctuation (`E-502`, `/api/v1`, `ERR_TIMEOUT`, `SEV1`) or capitals after the first
    letter (`DatabaseConnectionException`, `HTTP`)."""
    return bool(_IDENTIFIER_CHARS.search(term)) or any(c.isupper() for c in term[1:])


def build_query(text: str, scope: KeywordScope = "any") -> str | None:
    """An FTS5 query for user text, or None if nothing searchable remains.

    `any` matches chunks containing any term, `all` only chunks containing every term, and
    `identifiers` uses only the identifier-like terms (None if there are none). Every term is
    quoted, so FTS5 operators and column filters typed by the user have no special meaning.
    """
    terms: list[str] = []
    seen: set[str] = set()
    for match in _TERM.finditer(text):
        original = match.group()
        term = original.casefold()
        if term in _STOPWORDS or term in seen:
            continue
        if scope == "identifiers" and not is_identifier(original):
            continue
        seen.add(term)
        quoted = '"' + term.replace('"', '""') + '"'
        if _CYRILLIC_WORD.match(term) and len(term) >= 5:
            stem = term[: max(4, len(term) - 2)]
            quoted = f'"{stem}"*'
        terms.append(quoted)
        if len(terms) == _MAX_TERMS:
            break
    return f" {'AND' if scope == 'all' else 'OR'} ".join(terms) if terms else None


def keyword_candidates(
    conn: sqlite3.Connection,
    text: str,
    limit: int,
    document_ids: Sequence[str] | None = None,
    scope: KeywordScope = "any",
    collection_ids: Sequence[str] | None = None,
) -> list[tuple[int, float]]:
    """(chunk id, BM25 score; lower is better) of the best keyword matches among chunks of
    processed, enabled documents in scope (see `document_scope`)."""
    query = build_query(text, scope)
    if query is None:
        return []
    filter_sql, params = document_scope(document_ids, collection_ids)
    rows = conn.execute(
        "SELECT s.rowid, bm25(chunk_search, ?, ?) AS score FROM chunk_search s "
        "JOIN document_chunks c ON c.id = s.rowid "
        "JOIN documents d ON d.id = c.document_id AND d.status = 'processed' "
        f"WHERE chunk_search MATCH ? {filter_sql} "
        "ORDER BY score, s.rowid LIMIT ?",
        (*_BM25_WEIGHTS, query, *params, limit),
    ).fetchall()
    return [(int(row[0]), float(row[1])) for row in rows]


def document_scope(
    document_ids: Sequence[str] | None, collection_ids: Sequence[str] | None
) -> tuple[str, list[str]]:
    """SQL conditions on `d` (documents) and `c` (chunks) that every search applies: only
    enabled documents, optionally only the given documents and only members of the given
    collections (an empty list matches nothing). This is where collection access for
    assistants is enforced, independently of any prompt."""
    sql: list[str] = ["AND d.enabled = 1"]
    params: list[str] = []
    if document_ids is not None:
        if not document_ids:
            return "AND 0", []
        sql.append(f"AND c.document_id IN ({', '.join('?' * len(document_ids))})")
        params.extend(document_ids)
    if collection_ids is not None:
        if not collection_ids:
            return "AND 0", []
        sql.append(
            "AND c.document_id IN (SELECT document_id FROM document_collections "
            f"WHERE collection_id IN ({', '.join('?' * len(collection_ids))}))"
        )
        params.extend(collection_ids)
    return " ".join(sql), params
