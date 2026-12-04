"""Conversation persistence: conversations, messages and their citations."""

import json
import sqlite3
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from localmind.db import Database
from localmind.modules.conversations.models import (
    ChatMessageRecord,
    Citation,
    Conversation,
    MessageStatus,
)

TITLE_MAX = 80
_MESSAGE_COLUMNS = (
    "id, conversation_id, role, content, status, client_message_id, reply_to, model, "
    "knowledge_mode, retrieval_status, validation_status, finish_reason, error_code, "
    "diagnostics, created_at, completed_at"
)
_CITATION_COLUMNS = (
    "message_id, source_id, position, cited, document_id, chunk_id, document_deleted, "
    "document_name, page_start, page_end, section_title, section_path, excerpt, "
    "content_checksum"
)


class ConversationRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # Conversations

    def create(self, first_message: str, assistant_id: int | None = None) -> Conversation:
        now = _now()
        conversation = Conversation(uuid.uuid4().hex, _title(first_message), now, now, assistant_id)
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at, assistant_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    conversation.id,
                    conversation.title,
                    now.isoformat(),
                    now.isoformat(),
                    assistant_id,
                ),
            )
        return conversation

    def get(self, conversation_id: str) -> Conversation | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT id, title, created_at, updated_at, assistant_id FROM conversations "
                "WHERE id = ?",
                (conversation_id,),
            ).fetchone()
        return _conversation(row) if row else None

    def list_conversations(
        self, *, offset: int = 0, limit: int = 50
    ) -> tuple[list[Conversation], int]:
        with self.db.transaction() as conn:
            total = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at, assistant_id FROM conversations "
                "ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [_conversation(r) for r in rows], int(total)

    def delete(self, conversation_id: str) -> bool:
        with self.db.transaction() as conn:
            cursor = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        return cursor.rowcount > 0

    # Messages

    def add_user_message(
        self, conversation_id: str, content: str, client_message_id: str
    ) -> tuple[ChatMessageRecord, bool]:
        """Store a user message once per `client_message_id`. Returns (message, created)."""
        now = _now()
        with self.db.transaction() as conn:
            existing = conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages "
                "WHERE conversation_id = ? AND client_message_id = ?",
                (conversation_id, client_message_id),
            ).fetchone()
            if existing:
                return _message(existing), False
            message_id = uuid.uuid4().hex
            conn.execute(
                "INSERT INTO chat_messages (id, conversation_id, role, content, status, "
                "client_message_id, created_at, completed_at) "
                "VALUES (?, ?, 'user', ?, 'complete', ?, ?, ?)",
                (
                    message_id,
                    conversation_id,
                    content,
                    client_message_id,
                    now.isoformat(),
                    now.isoformat(),
                ),
            )
            _touch(conn, conversation_id, now)
            row = conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages WHERE id = ?", (message_id,)
            ).fetchone()
        return _message(row), True

    def start_reply(
        self, conversation_id: str, reply_to: str, *, model: str, knowledge_mode: str
    ) -> str:
        """Create a streaming assistant message answering `reply_to`."""
        now = _now()
        message_id = uuid.uuid4().hex
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO chat_messages (id, conversation_id, role, content, status, "
                "reply_to, model, knowledge_mode, created_at) "
                "VALUES (?, ?, 'assistant', '', 'streaming', ?, ?, ?, ?)",
                (message_id, conversation_id, reply_to, model, knowledge_mode, now.isoformat()),
            )
            _touch(conn, conversation_id, now)
        return message_id

    def finish_reply(
        self,
        message_id: str,
        *,
        content: str,
        status: MessageStatus,
        retrieval_status: str | None = None,
        validation_status: str | None = None,
        finish_reason: str | None = None,
        error_code: str | None = None,
        diagnostics: dict[str, object] | None = None,
        citations: Sequence[Citation] = (),
    ) -> None:
        """Complete an assistant message and store its sources, in one transaction."""
        now = _now().isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE chat_messages SET content = ?, status = ?, retrieval_status = ?, "
                "validation_status = ?, finish_reason = ?, error_code = ?, diagnostics = ?, "
                "completed_at = ? WHERE id = ?",
                (
                    content,
                    status,
                    retrieval_status,
                    validation_status,
                    finish_reason,
                    error_code,
                    json.dumps(diagnostics) if diagnostics is not None else None,
                    now,
                    message_id,
                ),
            )
            conn.execute("DELETE FROM message_citations WHERE message_id = ?", (message_id,))
            conn.executemany(
                f"INSERT INTO message_citations ({_CITATION_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        message_id,
                        c.source_id,
                        c.position,
                        int(c.cited),
                        c.document_id,
                        c.chunk_id,
                        c.document_name,
                        c.page_start,
                        c.page_end,
                        c.section_title,
                        json.dumps(list(c.section_path), ensure_ascii=False),
                        c.excerpt,
                        c.content_checksum,
                    )
                    for c in citations
                ],
            )

    def mark_interrupted(self) -> int:
        """At startup: replies that were streaming when the app stopped."""
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE chat_messages SET status = 'interrupted', completed_at = ? "
                "WHERE status = 'streaming'",
                (_now().isoformat(),),
            )
        return cursor.rowcount

    def messages(self, conversation_id: str) -> list[ChatMessageRecord]:
        """All messages in order, with their citations."""
        with self.db.transaction() as conn:
            rows = conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages WHERE conversation_id = ? "
                "ORDER BY created_at, rowid",
                (conversation_id,),
            ).fetchall()
            citations = _citations_for(conn, [r["id"] for r in rows])
        return [_message(r, citations.get(r["id"], ())) for r in rows]

    def get_message(self, message_id: str) -> ChatMessageRecord | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages WHERE id = ?", (message_id,)
            ).fetchone()
            if row is None:
                return None
            citations = _citations_for(conn, [message_id])
        return _message(row, citations.get(message_id, ()))

    def latest_reply(self, user_message_id: str) -> ChatMessageRecord | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM chat_messages WHERE reply_to = ? "
                "ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (user_message_id,),
            ).fetchone()
        return _message(row) if row else None


def _citations_for(
    conn: sqlite3.Connection, message_ids: list[str]
) -> dict[str, tuple[Citation, ...]]:
    if not message_ids:
        return {}
    rows = conn.execute(
        f"SELECT {_CITATION_COLUMNS}, "
        "CASE WHEN document_deleted = 1 OR document_id IS NULL THEN 'deleted' "
        "     WHEN chunk_id IS NOT NULL OR EXISTS (SELECT 1 FROM document_chunks c "
        "       WHERE c.document_id = m.document_id "
        "       AND c.content_checksum = m.content_checksum) THEN 'available' "
        "     ELSE 'changed' END AS availability "
        "FROM message_citations m "
        f"WHERE message_id IN ({', '.join('?' * len(message_ids))}) ORDER BY message_id, position",
        message_ids,
    ).fetchall()
    result: dict[str, list[Citation]] = {}
    for r in rows:
        result.setdefault(r["message_id"], []).append(
            Citation(
                source_id=r["source_id"],
                position=int(r["position"]),
                cited=bool(r["cited"]),
                document_id=r["document_id"],
                chunk_id=r["chunk_id"],
                document_name=r["document_name"],
                page_start=r["page_start"],
                page_end=r["page_end"],
                section_title=r["section_title"],
                section_path=tuple(json.loads(r["section_path"])),
                excerpt=r["excerpt"],
                content_checksum=r["content_checksum"],
                document_deleted=bool(r["document_deleted"]),
                availability=r["availability"],
            )
        )
    return {k: tuple(v) for k, v in result.items()}


def _touch(conn: sqlite3.Connection, conversation_id: str, now: datetime) -> None:
    conn.execute(
        "UPDATE conversations SET updated_at = ? WHERE id = ?", (now.isoformat(), conversation_id)
    )


def _title(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= TITLE_MAX else line[: TITLE_MAX - 1].rstrip() + "…"


def _now() -> datetime:
    return datetime.now(UTC)


def _conversation(row: sqlite3.Row) -> Conversation:
    return Conversation(
        id=row["id"],
        title=row["title"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        assistant_id=row["assistant_id"],
    )


def _message(row: sqlite3.Row, citations: tuple[Citation, ...] = ()) -> ChatMessageRecord:
    return ChatMessageRecord(
        id=row["id"],
        conversation_id=row["conversation_id"],
        role=row["role"],
        content=row["content"],
        status=row["status"],
        created_at=datetime.fromisoformat(row["created_at"]),
        client_message_id=row["client_message_id"],
        reply_to=row["reply_to"],
        model=row["model"],
        knowledge_mode=row["knowledge_mode"],
        retrieval_status=row["retrieval_status"],
        validation_status=row["validation_status"],
        finish_reason=row["finish_reason"],
        error_code=row["error_code"],
        diagnostics=json.loads(row["diagnostics"]) if row["diagnostics"] else None,
        completed_at=datetime.fromisoformat(row["completed_at"]) if row["completed_at"] else None,
        citations=citations,
    )
