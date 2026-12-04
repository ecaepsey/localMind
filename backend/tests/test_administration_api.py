"""Phase 6 administration API: collections, document management and assistants."""

import time
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.providers.fake import FakeProvider
from tests.test_chat import parse_sse

API = "/api/v1"
TERMINAL = b"# Terminal\n\nError E-502 means the payment terminal lost its connection.\n"
VACATION = b"# Vacation\n\nVacation requests are approved by the team lead.\n"


def upload(client: TestClient, name: str, data: bytes) -> str:
    response = client.post(f"{API}/documents", files={"file": (name, data, "text/markdown")})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def until(condition: Any, seconds: float = 10) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def document(client: TestClient, document_id: str) -> dict[str, Any]:
    return client.get(f"{API}/documents/{document_id}").json()  # type: ignore[no-any-return]


def indexed(client: TestClient, document_id: str) -> bool:
    items = client.get(f"{API}/knowledge/indexing", params={"document_id": document_id}).json()[
        "documents"
    ]
    return bool(items) and items[0]["indexing_status"] == "indexed"


def ready(client: TestClient, *names_and_data: tuple[str, bytes]) -> list[str]:
    ids = [upload(client, name, data) for name, data in names_and_data]
    for document_id in ids:
        until(lambda document_id=document_id: indexed(client, document_id))
    return ids


def create_collection(client: TestClient, name: str) -> str:
    response = client.post(f"{API}/collections", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def assistant_body(**overrides: object) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "Support",
        "system_prompt": "",
        "responsibilities": [],
        "response_rules": [],
        "knowledge": {
            "mode": "knowledge_only",
            "top_k": 5,
            "retrieval_mode": "hybrid",
            "min_similarity": None,
            "knowledge_budget_tokens": None,
            "strict_citations": False,
        },
        "collection_ids": None,
    }
    body.update(overrides)
    return body


# Collections


def test_collection_lifecycle(client: TestClient) -> None:
    (doc,) = ready(client, ("terminal.md", TERMINAL))
    tech = create_collection(client, "Техническая документация")
    duplicate = client.post(f"{API}/collections", json={"name": "ТЕХНИЧЕСКАЯ документация"})
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "collection_exists")
    assert client.post(f"{API}/collections", json={"name": "  "}).status_code == 422

    patched = client.patch(f"{API}/documents/{doc}", json={"collection_ids": [tech]})
    assert patched.json()["collection_ids"] == [tech]
    (listed,) = client.get(f"{API}/collections").json()["items"]
    assert (listed["document_count"], listed["ready_count"]) == (1, 1)

    renamed = client.put(f"{API}/collections/{tech}", json={"name": "Tech", "description": "x"})
    assert (renamed.json()["name"], renamed.json()["description"]) == ("Tech", "x")
    assert client.delete(f"{API}/collections/{tech}").status_code == 204
    # The document stays; only the grouping is removed.
    assert document(client, doc)["collection_ids"] == []
    assert client.delete(f"{API}/collections/{tech}").status_code == 404


def test_unknown_collection_is_rejected(client: TestClient) -> None:
    (doc,) = ready(client, ("terminal.md", TERMINAL))
    response = client.patch(f"{API}/documents/{doc}", json={"collection_ids": ["0" * 32]})
    assert (response.status_code, response.json()["error"]["code"]) == (422, "collection_not_found")


# Documents


def test_rename_does_not_reprocess_or_reindex(client: TestClient) -> None:
    (doc,) = ready(client, ("terminal.md", TERMINAL))
    before = document(client, doc)
    response = client.patch(f"{API}/documents/{doc}", json={"filename": "  ../Руководство.md "})
    assert response.status_code == 200
    after = response.json()
    assert after["filename"] == "Руководство.md"
    assert (after["status"], after["chunk_count"]) == ("processed", before["chunk_count"])
    assert after["processed_at"] == before["processed_at"]
    assert indexed(client, doc)
    search = client.post(f"{API}/knowledge/search", json={"query": "E-502"}).json()
    assert search["results"][0]["document_name"] == "Руководство.md"
    empty = client.patch(f"{API}/documents/{doc}", json={"filename": "///"})
    assert (empty.status_code, empty.json()["error"]["code"]) == (422, "invalid_filename")


def test_disabled_documents_are_kept_but_not_searched(client: TestClient) -> None:
    doc, other = ready(client, ("terminal.md", TERMINAL), ("vacation.md", VACATION))
    assert (
        client.patch(f"{API}/documents/{doc}", json={"enabled": False}).json()["enabled"] is False
    )
    for mode in ("hybrid", "semantic", "keyword"):
        result = client.post(
            f"{API}/knowledge/search", json={"query": "E-502 terminal", "mode": mode, "top_k": 10}
        ).json()
        assert doc not in {r["document_id"] for r in result["results"]}, mode
    listing = client.get(f"{API}/documents", params={"enabled": "false"}).json()
    assert [d["id"] for d in listing["items"]] == [doc]
    assert listing["stats"]["disabled"] == 1
    assert client.get(f"{API}/documents/{doc}/file").status_code == 200  # still stored
    client.patch(f"{API}/documents/{doc}", json={"enabled": True})
    result = client.post(f"{API}/knowledge/search", json={"query": "E-502"}).json()
    assert result["results"][0]["document_id"] == doc
    assert other


def test_replace_keeps_identity_and_reprocesses(client: TestClient, settings: Settings) -> None:
    (doc,) = ready(client, ("terminal.md", TERMINAL))
    tech = create_collection(client, "Tech")
    client.patch(f"{API}/documents/{doc}", json={"collection_ids": [tech], "enabled": False})
    old_files = list((settings.resolved_documents_dir() / doc).iterdir())

    new = b"# Terminal v2\n\nError E-777 means the printer is out of paper.\n"
    response = client.post(
        f"{API}/documents/{doc}/replace", files={"file": ("terminal-v2.md", new, "text/markdown")}
    )
    assert response.status_code == 200, response.text
    replaced = response.json()
    assert (replaced["id"], replaced["filename"]) == (doc, "terminal-v2.md")
    assert (replaced["collection_ids"], replaced["enabled"]) == ([tech], False)
    until(lambda: document(client, doc)["status"] == "processed")
    assert "E-777" in document(client, doc)["text_preview"]
    assert client.get(f"{API}/documents/{doc}/file").content == new
    files = list((settings.resolved_documents_dir() / doc).iterdir())
    assert len(files) == 1 and files[0] not in old_files  # the old version is removed

    same = client.post(
        f"{API}/documents/{doc}/replace", files={"file": ("again.md", new, "text/markdown")}
    )
    assert (same.status_code, same.json()["error"]["code"]) == (409, "document_unchanged")
    other = upload(client, "vacation.md", VACATION)
    taken = client.post(
        f"{API}/documents/{doc}/replace", files={"file": ("v.md", VACATION, "text/markdown")}
    )
    assert (taken.status_code, taken.json()["error"]["code"]) == (409, "document_duplicate")
    assert taken.json()["error"]["details"]["document_id"] == other


def test_bulk_actions(client: TestClient) -> None:
    a, b = ready(client, ("terminal.md", TERMINAL), ("vacation.md", VACATION))
    tech = create_collection(client, "Tech")
    missing = "f" * 32

    added = client.post(
        f"{API}/documents/bulk",
        json={"action": "add_to_collection", "document_ids": [a, missing], "collection_id": tech},
    ).json()
    assert added["succeeded"] == 1 and [f["document_id"] for f in added["failed"]] == [missing]
    in_tech = client.get(f"{API}/documents", params={"collection": tech}).json()["items"]
    assert [d["id"] for d in in_tech] == [a]
    uncollected = client.get(f"{API}/documents", params={"collection": "none"}).json()["items"]
    assert [d["id"] for d in uncollected] == [b]

    # "All matching" selection: disable everything in no collection.
    disabled = client.post(
        f"{API}/documents/bulk", json={"action": "disable", "filter": {"collection": "none"}}
    ).json()
    assert disabled == {"succeeded": 1, "failed": []}
    assert document(client, b)["enabled"] is False

    retried = client.post(f"{API}/documents/bulk", json={"action": "retry", "document_ids": [a]})
    assert retried.json()["failed"][0]["code"] == "document_not_failed"
    deleted = client.post(
        f"{API}/documents/bulk", json={"action": "delete", "document_ids": [a, b]}
    )
    assert deleted.json() == {"succeeded": 2, "failed": []}
    assert client.get(f"{API}/documents").json()["total"] == 0


@pytest.mark.parametrize(
    "body",
    [
        {"action": "delete"},
        {"action": "delete", "document_ids": [], "filter": {}},
        {"action": "add_to_collection", "document_ids": ["a" * 32]},
        {"action": "explode", "document_ids": ["a" * 32]},
        {"action": "delete", "document_ids": ["../x"]},
    ],
)
def test_bulk_validation(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post(f"{API}/documents/bulk", json=body).status_code == 422


# Assistants


def test_default_assistant_and_legacy_endpoints(client: TestClient) -> None:
    (default,) = client.get(f"{API}/assistants").json()["items"]
    assert default["is_default"] is True and default["collection_ids"] is None
    client.put(f"{API}/assistant/knowledge", json={**assistant_body()["knowledge"], "top_k": 3})
    (default,) = client.get(f"{API}/assistants").json()["items"]
    assert default["knowledge"]["top_k"] == 3


def test_assistant_lifecycle(client: TestClient) -> None:
    tech = create_collection(client, "Tech")
    created = client.post(f"{API}/assistants", json=assistant_body(collection_ids=[tech]))
    assert created.status_code == 201, created.text
    support = created.json()
    assert (support["name"], support["collection_ids"], support["is_default"]) == (
        "Support",
        [tech],
        False,
    )
    unknown = client.post(f"{API}/assistants", json=assistant_body(collection_ids=["0" * 32]))
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (422, "collection_not_found")

    updated = client.put(
        f"{API}/assistants/{support['id']}", json=assistant_body(name="Helpdesk")
    ).json()
    assert (updated["name"], updated["collection_ids"]) == ("Helpdesk", None)

    default_id = next(
        a["id"] for a in client.get(f"{API}/assistants").json()["items"] if a["is_default"]
    )
    refused = client.delete(f"{API}/assistants/{default_id}")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "assistant_is_default")
    made = client.post(f"{API}/assistants/{support['id']}/default").json()
    assert made["is_default"] is True
    items = client.get(f"{API}/assistants").json()["items"]
    assert [a["id"] for a in items if a["is_default"]] == [support["id"]]
    assert client.delete(f"{API}/assistants/{default_id}").status_code == 204
    assert client.get(f"{API}/assistants/{default_id}").status_code == 404


def test_chat_retrieves_only_from_the_assistants_collections(
    client: TestClient, fake: FakeProvider
) -> None:
    terminal, vacation = ready(client, ("terminal.md", TERMINAL), ("vacation.md", VACATION))
    hr = create_collection(client, "HR")
    client.patch(f"{API}/documents/{vacation}", json={"collection_ids": [hr]})
    hr_assistant = client.post(
        f"{API}/assistants", json=assistant_body(name="HR", collection_ids=[hr])
    ).json()

    def sources(**body: object) -> tuple[set[str], dict[str, Any]]:
        fake.replies = ["Answer [S1]."]
        payload = {
            "client_message_id": uuid.uuid4().hex,
            "message": "What does error E-502 on the terminal mean? Vacation?",
            **body,
        }
        events = parse_sse(client.post(f"{API}/chat/stream", json=payload).text)
        found = {
            s["document_id"] for name, data in events if name == "sources" for s in data["sources"]
        }
        start = next(data for name, data in events if name == "start")
        return found, start

    found, start = sources(assistant_id=hr_assistant["id"])
    assert found == {vacation} and start["assistant_id"] == hr_assistant["id"]
    # Follow-ups in the conversation keep its assistant, whatever the request says.
    again, _ = sources(conversation_id=start["conversation_id"], assistant_id=999)
    assert again == {vacation}
    conversation = client.get(f"{API}/conversations/{start['conversation_id']}").json()
    assert conversation["conversation"]["assistant_id"] == hr_assistant["id"]

    everything, start = sources()  # the default assistant sees all enabled documents
    assert terminal in everything  # outside the HR collection
    unknown = client.post(
        f"{API}/chat/stream",
        json={"client_message_id": "x1", "message": "Hi", "assistant_id": 999},
    )
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "assistant_not_found")

    # Deleting the assistant: its conversations continue with the default assistant.
    assert client.delete(f"{API}/assistants/{hr_assistant['id']}").status_code == 204
    detail = client.get(f"{API}/conversations/{start['conversation_id']}").json()
    assert detail["conversation"]["assistant_id"] is not None
