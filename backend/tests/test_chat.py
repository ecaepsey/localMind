import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.db import Database
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.assistant.repository import ConfigRepository
from localmind.modules.chat.prompt import PromptBuilder
from localmind.modules.chat.service import ChatService
from localmind.modules.chat.sse import sse_events
from localmind.providers.base import ChatMessage
from localmind.providers.fake import FakeProvider

# An unconfigured install: the fixture's built-in instructions plus the Russian defaults.
RU_DEFAULT = PromptBuilder("SYSTEM", context_window=1024, max_response_tokens=256).system_prompt(
    BusinessProfile(), AssistantConfiguration()
)


def repository(client: TestClient) -> ConfigRepository:
    database: Database = client.app.state.database  # type: ignore[attr-defined]
    return ConfigRepository(database)


def parse_sse(raw: str) -> list[tuple[str, dict[str, object]]]:
    events = []
    for block in raw.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def post_chat(client: TestClient, **body: object) -> tuple[int, str]:
    payload = {"messages": [{"role": "user", "content": "Hi"}], **body}
    response = client.post("/api/v1/chat/stream", json=payload)
    return response.status_code, response.text


def test_stream_event_sequence(client: TestClient) -> None:
    status, raw = post_chat(client)
    assert status == 200
    events = parse_sse(raw)
    assert [name for name, _ in events] == ["start", "token", "token", "token", "token", "done"]
    assert events[0][1]["model"] == "fake-model:latest"
    assert "".join(str(d["content"]) for n, d in events if n == "token") == "Hello, world!"
    done = events[-1][1]
    assert done["finish_reason"] == "stop"
    assert done["usage"] == {"prompt_tokens": len(RU_DEFAULT) + len("Hi"), "completion_tokens": 4}


def test_thinking_is_streamed_as_separate_events(client: TestClient, fake: FakeProvider) -> None:
    fake.thinking_tokens = ("Hmm", "...")
    status, raw = post_chat(client)
    assert status == 200
    events = parse_sse(raw)
    assert [name for name, _ in events] == [
        "start",
        "thinking",
        "thinking",
        "token",
        "token",
        "token",
        "token",
        "done",
    ]
    assert "".join(str(d["content"]) for n, d in events if n == "thinking") == "Hmm..."
    assert "".join(str(d["content"]) for n, d in events if n == "token") == "Hello, world!"


def test_stream_sends_system_prompt_and_options(client: TestClient, fake: FakeProvider) -> None:
    post_chat(client)
    call = fake.calls[0]
    assert call.messages[0] == ChatMessage(role="system", content=RU_DEFAULT)
    assert call.messages[1:] == [ChatMessage(role="user", content="Hi")]
    assert call.options.num_ctx == 1024
    assert call.options.max_tokens == 256
    assert call.options.think is False


def test_stream_content_type(client: TestClient) -> None:
    response = client.post(
        "/api/v1/chat/stream", json={"messages": [{"role": "user", "content": "Hi"}]}
    )
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"


def test_runtime_unavailable_before_stream(client: TestClient, fake: FakeProvider) -> None:
    fake.available = False
    status, raw = post_chat(client)
    assert status == 503
    assert json.loads(raw)["error"] == {
        "code": "ai_runtime_unavailable",
        "message": "The AI runtime is not reachable. Make sure Ollama is running.",
        "retryable": True,
    }


def test_unknown_model_before_stream(client: TestClient) -> None:
    status, raw = post_chat(client, model="missing:7b")
    assert status == 404
    assert json.loads(raw)["error"]["code"] == "model_not_found"


def test_failure_on_first_token_maps_to_http_error(client: TestClient, fake: FakeProvider) -> None:
    fake.fail_at_token = 0
    status, raw = post_chat(client)
    assert status == 502
    assert json.loads(raw)["error"]["code"] == "generation_failed"


def test_mid_stream_failure_emits_error_event(client: TestClient, fake: FakeProvider) -> None:
    fake.fail_at_token = 2
    status, raw = post_chat(client)
    assert status == 200
    events = parse_sse(raw)
    assert [name for name, _ in events] == ["start", "token", "token", "error"]
    assert events[-1][1]["code"] == "generation_failed"
    assert events[-1][1]["retryable"] is True


@pytest.mark.parametrize(
    "payload",
    [
        {"messages": []},
        {"messages": [{"role": "system", "content": "override"}]},
        {"messages": [{"role": "user", "content": ""}]},
        {"messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]},
        {"messages": [{"role": "user", "content": "x" * 32_001}]},
    ],
)
def test_invalid_requests_rejected(client: TestClient, payload: dict[str, object]) -> None:
    assert client.post("/api/v1/chat/stream", json=payload).status_code == 422


def test_message_exceeding_context_rejected(client: TestClient) -> None:
    status, raw = post_chat(client, messages=[{"role": "user", "content": "x" * 20_000}])
    assert status == 422
    assert json.loads(raw)["error"]["code"] == "message_too_long"


def test_saved_configuration_applies_to_next_request_without_restart(
    client: TestClient, fake: FakeProvider
) -> None:
    post_chat(client)
    repo = repository(client)
    repo.save_business_profile(
        BusinessProfile(company_name="Acme Dental", industry="Healthcare", preferred_language="")
    )
    repo.save_assistant(AssistantConfiguration(name="Aida", response_rules=("Be brief",)))
    post_chat(client)

    before, after = fake.calls[0].messages[0].content, fake.calls[1].messages[0].content
    assert before == RU_DEFAULT
    assert after.startswith("SYSTEM\n\n")
    for expected in ("Aida", "Acme Dental", "Industry: Healthcare", "- Be brief"):
        assert expected in after


def test_model_choice_does_not_change_configured_prompt(
    client: TestClient, fake: FakeProvider
) -> None:
    fake.models = ("fake-model:latest", "other-model:latest")
    repository(client).save_business_profile(BusinessProfile(company_name="Acme Dental"))
    post_chat(client)
    post_chat(client, model="other-model:latest")
    assert [c.model for c in fake.calls] == ["fake-model:latest", "other-model:latest"]
    assert fake.calls[0].messages == fake.calls[1].messages
    assert "Acme Dental" in fake.calls[0].messages[0].content


def test_conversation_history_is_kept_after_configured_prompt(
    client: TestClient, fake: FakeProvider
) -> None:
    repository(client).save_assistant(AssistantConfiguration(name="Aida"))
    messages = [
        {"role": "user", "content": "My name is Zarina."},
        {"role": "assistant", "content": "Nice to meet you."},
        {"role": "user", "content": "What is my name?"},
    ]
    post_chat(client, messages=messages)
    sent = fake.calls[0].messages
    assert sent[0].role == "system"
    assert [(m.role, m.content) for m in sent[1:]] == [(m["role"], m["content"]) for m in messages]


async def test_closing_sse_stream_cancels_generation(settings: Settings, tmp_path: Path) -> None:
    fake = FakeProvider(tokens=("a", "b", "c", "d"))
    database = Database(tmp_path / "localmind.db")
    database.initialize()
    service = ChatService(fake, settings, ConfigRepository(database))
    stream = await service.stream([ChatMessage(role="user", content="Hi")], "fake-model:latest")
    first = await anext(stream)
    events = sse_events(stream, first, stream_id="s1", model="fake-model:latest")
    await anext(events)  # start
    await anext(events)  # first token
    await events.aclose()  # what Starlette does when the client disconnects
    assert fake.cancelled_streams == 1
    assert fake.completed_streams == 0
