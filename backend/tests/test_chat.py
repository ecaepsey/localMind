"""Chat endpoint: streaming, persistence, configuration, errors and cancellation.

Most tests use General mode (no retrieval) so they check plain chat; knowledge behaviour is
covered in test_rag_service.py.
"""

import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.db import Database
from localmind.modules.assistant.models import (
    AssistantConfiguration,
    BusinessProfile,
    KnowledgeSettings,
)
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.chat.prompt import PromptBuilder
from localmind.modules.chat.service import ChatService
from localmind.modules.conversations.repository import ConversationRepository
from localmind.modules.knowledge.retrieval import RetrievalService
from localmind.modules.knowledge.store import IndexStore
from localmind.modules.rag.service import RAGService
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider

API = "/api/v1/chat/stream"
# An unconfigured install: the fixture's built-in instructions plus the Russian defaults.
RU_DEFAULT = PromptBuilder("SYSTEM", context_window=1024, max_response_tokens=256).system_prompt(
    BusinessProfile(), AssistantConfiguration()
)


def repository(client: TestClient) -> ConfigRepository:
    return ConfigRepository(client.app.state.database)  # type: ignore[attr-defined]


def conversations(client: TestClient) -> ConversationRepository:
    return ConversationRepository(client.app.state.database)  # type: ignore[attr-defined]


@pytest.fixture
def general(client: TestClient) -> TestClient:
    repository(client).save_knowledge_settings(KnowledgeSettings(mode="general"))
    return client


def parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in raw.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def send(client: TestClient, message: str = "Hi", **body: object) -> tuple[int, Any]:
    """(status, events) for a stream, or (status, error body) for a rejected request."""
    payload = {"client_message_id": uuid.uuid4().hex, "message": message, **body}
    response = client.post(API, json=payload)
    if response.status_code != 200:
        return response.status_code, response.json()
    return 200, parse_sse(response.text)


def names(events: Any) -> list[str]:
    return [name for name, _ in events]


def test_stream_event_sequence_and_persistence(general: TestClient) -> None:
    status, events = send(general)
    assert status == 200
    assert names(events) == ["start", "token", "token", "token", "token", "done"]
    start, done = events[0][1], events[-1][1]
    assert start["model"] == "fake-model:latest"
    assert start["knowledge_mode"] == "general"
    assert "".join(d["content"] for n, d in events if n == "token") == "Hello, world!"
    assert (done["finish_reason"], done["validation_status"], done["content"]) == (
        "stop",
        "general",
        "Hello, world!",
    )
    assert done["citations"] == []
    messages = conversations(general).messages(start["conversation_id"])
    assert [(m.role, m.content, m.status) for m in messages] == [
        ("user", "Hi", "complete"),
        ("assistant", "Hello, world!", "complete"),
    ]
    assert messages[1].id == start["message_id"] == done["message_id"]
    assert messages[1].diagnostics and messages[1].diagnostics["output_tokens"] == 4


def test_thinking_is_streamed_as_separate_events(general: TestClient, fake: FakeProvider) -> None:
    fake.thinking_tokens = ("Hmm", "...")
    _, events = send(general)
    assert names(events)[:3] == ["start", "thinking", "thinking"]
    assert events[-1][1]["content"] == "Hello, world!"


def test_system_prompt_and_options(
    general: TestClient, fake: FakeProvider, settings: Settings
) -> None:
    send(general)
    call = fake.calls[0]
    assert call.messages[0].role == "system"
    assert call.messages[0].content == RU_DEFAULT
    assert call.messages[-1].content == "Hi"
    assert call.options.num_ctx == settings.context_window
    assert call.options.max_tokens == settings.max_response_tokens
    assert call.options.think is False


def test_history_comes_from_the_server(general: TestClient, fake: FakeProvider) -> None:
    _, first = send(general, "My name is Zarina.")
    conversation_id = first[0][1]["conversation_id"]
    fake.tokens = ("Your name is Zarina.",)
    _, second = send(general, "What is my name?", conversation_id=conversation_id)
    assert second[0][1]["conversation_id"] == conversation_id
    sent = fake.calls[1].messages
    assert [(m.role, m.content) for m in sent[1:]] == [
        ("user", "My name is Zarina."),
        ("assistant", "Hello, world!"),
        ("user", "What is my name?"),
    ]
    assert len(conversations(general).messages(conversation_id)) == 4


def test_saved_configuration_applies_without_restart(
    general: TestClient, fake: FakeProvider
) -> None:
    send(general)
    repo = repository(general)
    repo.save_business_profile(
        BusinessProfile(company_name="Acme Dental", industry="Healthcare", preferred_language="")
    )
    repo.save_assistant(AssistantConfiguration(name="Aida", response_rules=("Be brief",)))
    send(general)
    before, after = fake.calls[0].messages[0].content, fake.calls[1].messages[0].content
    assert before == RU_DEFAULT
    for expected in ("Aida", "Acme Dental", "Industry: Healthcare", "- Be brief"):
        assert expected in after


def test_model_choice_does_not_change_configured_prompt(
    general: TestClient, fake: FakeProvider
) -> None:
    fake.models = ("fake-model:latest", "other-model:latest")
    repository(general).save_business_profile(BusinessProfile(company_name="Acme Dental"))
    send(general)
    send(general, model="other-model:latest")
    assert [c.model for c in fake.calls] == ["fake-model:latest", "other-model:latest"]
    assert fake.calls[0].messages == fake.calls[1].messages


def test_duplicate_message_is_not_stored_twice(general: TestClient) -> None:
    client_id = uuid.uuid4().hex
    first = general.post(API, json={"client_message_id": client_id, "message": "Hi"})
    conversation_id = parse_sse(first.text)[0][1]["conversation_id"]
    again = general.post(
        API,
        json={"client_message_id": client_id, "message": "Hi", "conversation_id": conversation_id},
    )
    assert (again.status_code, again.json()["error"]["code"]) == (409, "duplicate_message")
    assert len(conversations(general).messages(conversation_id)) == 2


def test_resending_a_failed_message_retries_without_duplicating(
    general: TestClient, fake: FakeProvider
) -> None:
    fake.fail_at_token = 0
    client_id = uuid.uuid4().hex
    first = parse_sse(
        general.post(API, json={"client_message_id": client_id, "message": "Hi"}).text
    )
    conversation_id = first[0][1]["conversation_id"]
    assert names(first)[-1] == "error"
    fake.fail_at_token = None
    retry = general.post(
        API,
        json={"client_message_id": client_id, "message": "Hi", "conversation_id": conversation_id},
    )
    assert names(parse_sse(retry.text))[-1] == "done"
    messages = conversations(general).messages(conversation_id)
    assert [(m.role, m.status) for m in messages] == [
        ("user", "complete"),
        ("assistant", "failed"),
        ("assistant", "complete"),
    ]
    # The failed attempt is not part of the history sent to the model.
    assert [m.role for m in fake.calls[1].messages] == ["system", "user"]


def test_runtime_unavailable_is_an_error_event(general: TestClient, fake: FakeProvider) -> None:
    fake.available = False
    status, events = send(general)
    assert status == 200
    assert names(events) == ["start", "error"]
    error = events[-1][1]
    assert (error["code"], error["retryable"]) == ("ai_runtime_unavailable", True)
    reply = conversations(general).get_message(events[0][1]["message_id"])
    assert reply is not None and (reply.status, reply.error_code) == (
        "failed",
        "ai_runtime_unavailable",
    )


def test_unknown_model_is_an_error_event(general: TestClient) -> None:
    _, events = send(general, model="missing:latest")
    assert events[-1] == (
        "error",
        {
            "code": "model_not_found",
            "message": "Model 'missing:latest' is not installed in the AI runtime.",
            "retryable": False,
        },
    )


def test_mid_stream_failure_keeps_partial_text(general: TestClient, fake: FakeProvider) -> None:
    fake.fail_at_token = 2
    _, events = send(general)
    assert names(events) == ["start", "token", "token", "error"]
    assert events[-1][1]["code"] == "generation_failed"
    reply = conversations(general).get_message(events[0][1]["message_id"])
    assert reply is not None and (reply.status, reply.content) == ("failed", "Hello, ")


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"message": "Hi"},
        {"client_message_id": "c1"},
        {"client_message_id": "c1", "message": "   "},
        {"client_message_id": "bad id!", "message": "Hi"},
        {"client_message_id": "c1", "message": "Hi", "conversation_id": "nope"},
        {"client_message_id": "c1", "message": "x" * 32_001},
        {"client_message_id": "c1", "message": "Hi", "messages": []},
    ],
)
def test_invalid_requests_rejected(client: TestClient, payload: dict[str, object]) -> None:
    assert client.post(API, json=payload).status_code == 422


def test_unknown_conversation(client: TestClient) -> None:
    status, body = send(client, conversation_id="f" * 32)
    assert status == 404 and body["error"]["code"] == "conversation_not_found"


def test_message_exceeding_context_rejected(client: TestClient) -> None:
    status, body = send(client, "x" * 20_000)
    assert (status, body["error"]["code"]) == (422, "message_too_long")
    assert conversations(client).list_conversations()[1] == 0  # nothing stored


async def test_closing_the_stream_stops_generation_and_keeps_partial_text(
    settings: Settings, tmp_path: Path
) -> None:
    fake = FakeProvider(tokens=("a", "b", "c", "d"))
    database = Database(tmp_path / "localmind.db")
    database.initialize()
    ConfigRepository(database).save_knowledge_settings(KnowledgeSettings(mode="general"))
    embeddings = FakeEmbeddingProvider()
    rag = RAGService(
        database,
        ChatService(fake, settings),
        PromptBuilder.from_settings(settings),
        RetrievalService(database, IndexStore(database), embeddings),
        context_window=settings.context_window,
        max_response_tokens=settings.max_response_tokens,
    )
    turn = await rag.prepare(conversation_id=None, client_message_id="c1", message="Hi", model=None)
    events = rag.stream(turn)
    assert (await anext(events)).name == "start"
    assert (await anext(events)).name == "token"
    await events.aclose()  # what Starlette does on disconnect
    assert fake.cancelled_streams == 1 and fake.completed_streams == 0
    reply = ConversationRepository(database).get_message(turn.reply_id)
    assert reply is not None and (reply.status, reply.content) == ("stopped", "a")
