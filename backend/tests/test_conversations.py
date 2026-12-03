from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localmind.db import Database
from localmind.modules.conversations.models import Citation
from localmind.modules.conversations.repository import ConversationRepository
from localmind.modules.documents.repository import DocumentRepository
from tests.knowledge_helpers import add_document


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "localmind.db")
    database.initialize()
    return database


@pytest.fixture
def repo(db: Database) -> ConversationRepository:
    return ConversationRepository(db)


def citation(
    source_id: str,
    position: int,
    document_id: str,
    chunk_id: int,
    checksum: str,
    *,
    cited: bool = True,
) -> Citation:
    return Citation(
        source_id=source_id,
        position=position,
        cited=cited,
        document_id=document_id,
        chunk_id=chunk_id,
        document_name="guide.pdf",
        page_start=12,
        page_end=12,
        section_title="Troubleshooting",
        section_path=("Guide", "Troubleshooting"),
        excerpt="Error 502 means the host is unreachable.",
        content_checksum=checksum,
    )


def test_conversation_title_and_listing(repo: ConversationRepository) -> None:
    first = repo.create("  How do I fix\nerror 502?  ")
    second = repo.create("x" * 200)
    assert first.title == "How do I fix error 502?"
    assert len(second.title) == 80 and second.title.endswith("…")
    items, total = repo.list_conversations()
    assert total == 2 and items[0].id == second.id


def test_user_messages_are_idempotent(repo: ConversationRepository) -> None:
    conversation = repo.create("q")
    message, created = repo.add_user_message(conversation.id, "Hello", "client-1")
    again, created_again = repo.add_user_message(conversation.id, "Hello", "client-1")
    assert created and not created_again
    assert again.id == message.id
    assert [m.content for m in repo.messages(conversation.id)] == ["Hello"]


def test_reply_with_citations_round_trip(repo: ConversationRepository, db: Database) -> None:
    documents = DocumentRepository(db)
    document = add_document(documents, ["Error 502 means the host is unreachable."])
    chunk = documents.chunks(document.id)[0][0]
    conversation = repo.create("q")
    user, _ = repo.add_user_message(conversation.id, "What is 502?", "c1")
    reply_id = repo.start_reply(
        conversation.id, user.id, model="qwen3:1.7b", knowledge_mode="knowledge_only"
    )
    assert repo.get_message(reply_id).status == "streaming"  # type: ignore[union-attr]
    repo.finish_reply(
        reply_id,
        content="The host is unreachable. [S1]",
        status="complete",
        retrieval_status="completed",
        validation_status="supported",
        finish_reason="stop",
        diagnostics={"retrieval_ms": 12.5},
        citations=[
            citation("S1", 1, document.id, chunk.id, chunk.content_checksum),
            citation("S2", 2, document.id, chunk.id, chunk.content_checksum, cited=False),
        ],
    )
    reopened = ConversationRepository(Database(db.path))
    messages = reopened.messages(conversation.id)
    assert [m.role for m in messages] == ["user", "assistant"]
    reply = messages[1]
    assert (reply.status, reply.validation_status, reply.model) == (
        "complete",
        "supported",
        "qwen3:1.7b",
    )
    assert reply.diagnostics == {"retrieval_ms": 12.5}
    assert [(c.source_id, c.cited, c.availability) for c in reply.citations] == [
        ("S1", True, "available"),
        ("S2", False, "available"),
    ]
    assert reply.citations[0].section_path == ("Guide", "Troubleshooting")
    assert reopened.latest_reply(user.id).id == reply_id  # type: ignore[union-attr]


def test_interrupted_replies_are_marked(repo: ConversationRepository) -> None:
    conversation = repo.create("q")
    user, _ = repo.add_user_message(conversation.id, "q", "c1")
    reply_id = repo.start_reply(conversation.id, user.id, model="m", knowledge_mode="general")
    assert repo.mark_interrupted() == 1
    assert repo.get_message(reply_id).status == "interrupted"  # type: ignore[union-attr]


def test_deleting_a_document_erases_cited_excerpts(
    repo: ConversationRepository, db: Database
) -> None:
    documents = DocumentRepository(db)
    document = add_document(documents, ["Secret procedure text."])
    chunk = documents.chunks(document.id)[0][0]
    conversation = repo.create("q")
    user, _ = repo.add_user_message(conversation.id, "q", "c1")
    reply_id = repo.start_reply(
        conversation.id, user.id, model="m", knowledge_mode="knowledge_only"
    )
    repo.finish_reply(
        reply_id,
        content="x [S1]",
        status="complete",
        citations=[citation("S1", 1, document.id, chunk.id, chunk.content_checksum)],
    )
    documents.delete(document.id)
    source = repo.get_message(reply_id).citations[0]  # type: ignore[union-attr]
    assert (source.availability, source.excerpt, source.document_id, source.chunk_id) == (
        "deleted",
        None,
        None,
        None,
    )
    assert source.document_name == "guide.pdf"  # the reference itself is kept


def test_reprocessed_documents(repo: ConversationRepository, db: Database) -> None:
    documents = DocumentRepository(db)
    document = add_document(documents, ["Old text.", "Kept text."])
    old, kept = documents.chunks(document.id)[0]
    conversation = repo.create("q")
    user, _ = repo.add_user_message(conversation.id, "q", "c1")
    reply_id = repo.start_reply(
        conversation.id, user.id, model="m", knowledge_mode="knowledge_only"
    )
    repo.finish_reply(
        reply_id,
        content="x [S1] [S2]",
        status="complete",
        citations=[
            citation("S1", 1, document.id, old.id, old.content_checksum),
            citation("S2", 2, document.id, kept.id, kept.content_checksum),
        ],
    )
    # Reprocessing replaces the chunks; "Kept text." comes back with the same checksum.
    with db.transaction() as conn:
        conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (document.id,))
        conn.execute(
            "INSERT INTO document_chunks (document_id, chunk_index, content, token_count, "
            "section_path, content_checksum, created_at) "
            "VALUES (?, 0, 'Kept text.', 1, '[]', ?, 'now')",
            (document.id, kept.content_checksum),
        )
    sources = repo.get_message(reply_id).citations  # type: ignore[union-attr]
    assert [(s.availability, s.chunk_id, s.excerpt is not None) for s in sources] == [
        ("changed", None, True),
        ("available", None, True),
    ]


def test_deleting_a_conversation_removes_messages_and_citations(
    repo: ConversationRepository, db: Database
) -> None:
    conversation = repo.create("q")
    user, _ = repo.add_user_message(conversation.id, "q", "c1")
    reply_id = repo.start_reply(conversation.id, user.id, model="m", knowledge_mode="general")
    repo.finish_reply(reply_id, content="a", status="complete")
    assert repo.delete(conversation.id)
    assert not repo.delete(conversation.id)
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 0


def test_conversation_api(client: TestClient) -> None:
    app_db = client.app.state.database  # type: ignore[attr-defined]
    repo = ConversationRepository(app_db)
    conversation = repo.create("Question")
    user, _ = repo.add_user_message(conversation.id, "Question", "c1")
    reply_id = repo.start_reply(conversation.id, user.id, model="m", knowledge_mode="general")
    repo.finish_reply(reply_id, content="Answer", status="complete")

    listing = client.get("/api/v1/conversations").json()
    assert listing["total"] == 1 and listing["items"][0]["title"] == "Question"
    detail = client.get(f"/api/v1/conversations/{conversation.id}").json()
    assert [m["content"] for m in detail["messages"]] == ["Question", "Answer"]
    assert detail["messages"][1]["citations"] == []
    sources = client.get(f"/api/v1/chat/messages/{reply_id}/sources").json()
    assert sources == {"message_id": reply_id, "sources": []}
    assert client.get(f"/api/v1/chat/messages/{'f' * 32}/sources").status_code == 404
    assert (
        client.get(f"/api/v1/conversations/{'f' * 32}").json()["error"]["code"]
        == "conversation_not_found"
    )
    assert client.get("/api/v1/conversations/not-an-id").status_code == 422
    assert client.delete(f"/api/v1/conversations/{conversation.id}").status_code == 204
    assert client.delete(f"/api/v1/conversations/{conversation.id}").status_code == 404
