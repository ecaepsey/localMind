import json

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.modules.assistant.models import DEFAULT_RESPONSE_RULES, DEFAULT_RESPONSIBILITIES
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider

PROFILE = {
    "company_name": "Acme Dental",
    "industry": "Healthcare",
    "description": "A family dental clinic.",
    "preferred_language": "English",
}
ASSISTANT = {
    "name": "Aida",
    "system_prompt": "Be warm.",
    "responsibilities": ["Answer questions about opening hours"],
    "response_rules": ["Never give a medical diagnosis"],
}
# What an install that was never configured returns: a Russian-language assistant.
DEFAULT_PROFILE = {
    "company_name": "",
    "industry": "",
    "description": "",
    "preferred_language": "Русский",
}
DEFAULT_ASSISTANT = {
    "name": "",
    "system_prompt": "",
    "responsibilities": list(DEFAULT_RESPONSIBILITIES),
    "response_rules": list(DEFAULT_RESPONSE_RULES),
}


def test_unsaved_configuration_reads_as_empty(client: TestClient) -> None:
    assert client.get("/api/v1/business-profile").json() == DEFAULT_PROFILE
    assert client.get("/api/v1/assistant").json() == DEFAULT_ASSISTANT


def test_business_profile_round_trip(client: TestClient) -> None:
    response = client.put("/api/v1/business-profile", json=PROFILE)
    assert response.status_code == 200
    assert response.json() == PROFILE
    assert client.get("/api/v1/business-profile").json() == PROFILE


def test_assistant_round_trip(client: TestClient) -> None:
    response = client.put("/api/v1/assistant", json=ASSISTANT)
    assert response.status_code == 200
    assert response.json() == ASSISTANT
    assert client.get("/api/v1/assistant").json() == ASSISTANT


def test_strings_are_trimmed_and_empty_list_items_dropped(client: TestClient) -> None:
    body = {**ASSISTANT, "name": "  Aida  ", "response_rules": ["  Be brief ", "", "   "]}
    saved = client.put("/api/v1/assistant", json=body).json()
    assert saved["name"] == "Aida"
    assert saved["response_rules"] == ["Be brief"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/business-profile", {**PROFILE, "company_name": "x" * 201}),
        ("/api/v1/business-profile", {**PROFILE, "description": "x" * 2001}),
        ("/api/v1/business-profile", {**PROFILE, "preferred_language": "x" * 51}),
        ("/api/v1/business-profile", {k: v for k, v in PROFILE.items() if k != "industry"}),
        ("/api/v1/business-profile", {**PROFILE, "unknown": "x"}),
        ("/api/v1/business-profile", {**PROFILE, "company_name": 42}),
        ("/api/v1/assistant", {**ASSISTANT, "name": "x" * 101}),
        ("/api/v1/assistant", {**ASSISTANT, "system_prompt": "x" * 4001}),
        ("/api/v1/assistant", {**ASSISTANT, "responsibilities": ["x"] * 21}),
        ("/api/v1/assistant", {**ASSISTANT, "response_rules": ["x" * 301]}),
        ("/api/v1/assistant", {**ASSISTANT, "response_rules": "not a list"}),
    ],
)
def test_invalid_configuration_rejected_and_not_saved(
    client: TestClient, path: str, body: dict[str, object]
) -> None:
    assert client.put(path, json=body).status_code == 422
    assert client.get(path).json() in (DEFAULT_PROFILE, DEFAULT_ASSISTANT)


def test_limits_count_characters_after_trimming(client: TestClient) -> None:
    body = {**PROFILE, "company_name": "  " + "x" * 200 + "  "}
    assert client.put("/api/v1/business-profile", json=body).status_code == 200


def test_configuration_too_long_for_context_rejected(client: TestClient) -> None:
    # Test settings: context 1024, response 256, so the system message limit is 384 tokens.
    response = client.put("/api/v1/assistant", json={**ASSISTANT, "system_prompt": "x" * 1600})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "configuration_too_long"
    assert error["retryable"] is False
    assert client.get("/api/v1/assistant").json() == DEFAULT_ASSISTANT


def test_size_check_combines_profile_and_assistant(client: TestClient) -> None:
    assert client.put("/api/v1/assistant", json=ASSISTANT).status_code == 200
    profile = {**PROFILE, "description": "d" * 900}
    assert client.put("/api/v1/business-profile", json=profile).status_code == 200
    response = client.put("/api/v1/assistant", json={**ASSISTANT, "system_prompt": "x" * 900})
    assert response.json()["error"]["code"] == "configuration_too_long"


def test_json_sent_as_text_plain_is_rejected(client: TestClient) -> None:
    # A cross-site HTML form can only send text/plain; it must never change configuration.
    response = client.put(
        "/api/v1/business-profile",
        content=json.dumps(PROFILE),
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 422
    assert client.get("/api/v1/business-profile").json() == DEFAULT_PROFILE


def test_configuration_survives_app_restart(settings: Settings) -> None:
    with TestClient(
        create_app(settings, provider=FakeProvider(), embedding_provider=FakeEmbeddingProvider())
    ) as first:
        first.put("/api/v1/business-profile", json=PROFILE)
        first.put("/api/v1/assistant", json=ASSISTANT)
    with TestClient(
        create_app(settings, provider=FakeProvider(), embedding_provider=FakeEmbeddingProvider())
    ) as second:
        assert second.get("/api/v1/business-profile").json() == PROFILE
        assert second.get("/api/v1/assistant").json() == ASSISTANT


def test_configuration_saved_through_api_reaches_the_model(
    client: TestClient, fake: FakeProvider
) -> None:
    client.put("/api/v1/business-profile", json=PROFILE)
    client.put("/api/v1/assistant", json=ASSISTANT)
    client.post("/api/v1/chat/stream", json={"client_message_id": "c1", "message": "Hi"})
    system = fake.calls[0].messages[0].content
    for expected in (
        "Aida",
        "Acme Dental",
        "Industry: Healthcare",
        "A family dental clinic.",
        "- Answer questions about opening hours",
        "- Never give a medical diagnosis",
        "Always reply in English",
        "Be warm.",
    ):
        assert expected in system


def test_russian_profile_switches_prompt_to_russian(client: TestClient, fake: FakeProvider) -> None:
    client.put("/api/v1/business-profile", json={**PROFILE, "preferred_language": "Русский"})
    client.put("/api/v1/assistant", json={**ASSISTANT, "name": "Бин"})
    client.post("/api/v1/chat/stream", json={"client_message_id": "c1", "message": "Привет"})
    system = fake.calls[0].messages[0].content
    assert "## Компания\nТы — ассистент компании Acme Dental." in system
    assert "Тебя зовут Бин." in system
    assert "Всегда отвечай на русском языке" in system


def test_preferred_language_can_be_cleared(client: TestClient, fake: FakeProvider) -> None:
    saved = client.put(
        "/api/v1/business-profile", json={**DEFAULT_PROFILE, "preferred_language": ""}
    )
    assert saved.json()["preferred_language"] == ""
    client.post("/api/v1/chat/stream", json={"client_message_id": "c1", "message": "Hi"})
    system = fake.calls[0].messages[0].content
    assert "## Язык" not in system
    assert "## Language" not in system


def test_defaults_can_be_replaced_with_empty_lists(client: TestClient) -> None:
    body = {**DEFAULT_ASSISTANT, "responsibilities": [], "response_rules": []}
    assert client.put("/api/v1/assistant", json=body).status_code == 200
    assert client.get("/api/v1/assistant").json() == body


KNOWLEDGE = {
    "mode": "assisted",
    "top_k": 3,
    "retrieval_mode": "semantic",
    "min_similarity": 0.4,
    "knowledge_budget_tokens": 300,
    "strict_citations": True,
}


def test_knowledge_settings_default_and_round_trip(client: TestClient, settings: Settings) -> None:
    assert client.get("/api/v1/assistant/knowledge").json() == {
        "mode": "knowledge_only",
        "top_k": 5,
        "retrieval_mode": "hybrid",
        "min_similarity": None,
        "knowledge_budget_tokens": None,
        "strict_citations": False,
    }
    assert client.put("/api/v1/assistant/knowledge", json=KNOWLEDGE).json() == KNOWLEDGE
    # Saving knowledge settings first creates the assistant with its defaults.
    assert client.get("/api/v1/assistant").json() == DEFAULT_ASSISTANT
    with TestClient(create_app(settings, FakeProvider(), FakeEmbeddingProvider())) as again:
        assert again.get("/api/v1/assistant/knowledge").json() == KNOWLEDGE
    # Saving the assistant keeps the knowledge settings.
    client.put("/api/v1/assistant", json=ASSISTANT)
    assert client.get("/api/v1/assistant/knowledge").json() == KNOWLEDGE


@pytest.mark.parametrize(
    "change",
    [
        {"mode": "rag"},
        {"top_k": 0},
        {"top_k": 11},
        {"retrieval_mode": "fuzzy"},
        {"min_similarity": 2},
        {"knowledge_budget_tokens": 100},
        {"extra": True},
    ],
)
def test_invalid_knowledge_settings(client: TestClient, change: dict[str, object]) -> None:
    response = client.put("/api/v1/assistant/knowledge", json={**KNOWLEDGE, **change})
    assert response.status_code == 422


def test_knowledge_budget_must_leave_room(client: TestClient) -> None:
    # Test settings: context 1024, response 256, so at most 384 tokens for knowledge.
    response = client.put(
        "/api/v1/assistant/knowledge", json={**KNOWLEDGE, "knowledge_budget_tokens": 385}
    )
    assert response.json()["error"]["code"] == "knowledge_budget_too_large"
