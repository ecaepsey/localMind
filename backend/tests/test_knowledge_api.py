import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider

API = "/api/v1"
GUIDE = (
    b"# Terminal guide\n\n## Errors\n\nError 502 means the payment terminal lost the server.\n\n"
    b"## Setup\n\nConnect DEVICE-X200 to the router with a network cable.\n"
)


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


def indexing(client: TestClient, document_id: str) -> dict[str, Any]:
    items = client.get(f"{API}/knowledge/indexing", params={"document_id": document_id}).json()
    return items["documents"][0] if items["documents"] else {}


def indexed(client: TestClient, document_id: str) -> bool:
    return indexing(client, document_id).get("indexing_status") == "indexed"


def test_uploaded_document_is_indexed_and_searchable(client: TestClient) -> None:
    document_id = upload(client, "terminal-guide.md", GUIDE)
    until(lambda: indexed(client, document_id))
    item = indexing(client, document_id)
    assert item["progress"] == 100 and item["indexed_chunks"] == item["total_chunks"] > 0

    status = client.get(f"{API}/knowledge/status").json()
    assert status["model"]["state"] == "ready" and status["model"]["installed"]
    assert status["index"]["model_name"] == "fake-embed"
    assert status["index"]["dimension"] == 32 and status["index"]["embeddings"] > 0
    assert status["documents"] == {"indexed": 1}
    assert status["rebuild"] is None and status["vector_search_available"]

    response = client.post(f"{API}/knowledge/search", json={"query": "error 502 payment terminal"})
    assert response.status_code == 200
    result = response.json()
    assert (result["requested_mode"], result["effective_mode"], result["warnings"]) == (
        "hybrid",
        "hybrid",
        [],
    )
    best = result["results"][0]
    assert best["document_name"] == "terminal-guide.md"
    assert best["document_id"] == document_id
    assert best["section_path"] == ["Terminal guide", "Errors"]
    assert "Error 502" in best["content"]
    assert best["semantic_rank"] and best["keyword_rank"] and best["hybrid_score"]
    assert "storage_path" not in best


def test_identifier_search_in_keyword_mode(client: TestClient) -> None:
    document_id = upload(client, "guide.md", GUIDE)
    until(lambda: indexed(client, document_id))
    result = client.post(
        f"{API}/knowledge/search", json={"query": "DEVICE-X200", "mode": "keyword", "top_k": 3}
    ).json()
    assert result["effective_mode"] == "keyword"
    assert "DEVICE-X200" in result["results"][0]["content"]
    assert result["results"][0]["semantic_score"] is None


def test_deleted_document_is_not_returned(client: TestClient) -> None:
    document_id = upload(client, "guide.md", GUIDE)
    until(lambda: indexed(client, document_id))
    assert client.delete(f"{API}/documents/{document_id}").status_code == 204
    for mode in ("hybrid", "semantic", "keyword"):
        result = client.post(
            f"{API}/knowledge/search", json={"query": "error 502 terminal", "mode": mode}
        ).json()
        assert result["results"] == []
    assert indexing(client, document_id) == {}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"query": ""}, None),
        ({"query": "   "}, None),
        ({"query": "x" * 1001}, "query_too_long"),
        ({"query": "x", "top_k": 0}, None),
        ({"query": "x", "top_k": 51}, "invalid_top_k"),
        ({"query": "x", "mode": "magic"}, None),
        ({"query": "x", "unknown": 1}, None),
        ({}, None),
    ],
)
def test_invalid_search_requests(
    client: TestClient, body: dict[str, Any], code: str | None
) -> None:
    response = client.post(f"{API}/knowledge/search", json=body)
    assert response.status_code == 422
    if code:
        assert response.json()["error"]["code"] == code


def test_cross_origin_search_is_rejected(client: TestClient) -> None:
    response = client.post(
        f"{API}/knowledge/search",
        json={"query": "x"},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_reindex_endpoints(client: TestClient, embeddings: FakeEmbeddingProvider) -> None:
    document_id = upload(client, "guide.md", GUIDE)
    until(lambda: indexed(client, document_id))
    assert client.post(f"{API}/documents/{document_id}/reindex").status_code == 202
    missing = client.post(f"{API}/documents/{'f' * 32}/reindex")
    assert missing.json()["error"]["code"] == "document_not_found"
    assert client.post(f"{API}/knowledge/reindex", json={}).status_code == 202
    first_index = client.get(f"{API}/knowledge/status").json()["index"]

    calls = len(embeddings.calls)
    assert client.post(f"{API}/knowledge/reindex", json={"rebuild": True}).status_code == 202
    until(lambda: client.get(f"{API}/knowledge/status").json()["rebuild"] is None)
    until(lambda: indexed(client, document_id))
    assert len(embeddings.calls) > calls  # embedded again into the new index
    assert client.get(f"{API}/knowledge/status").json()["index"] == first_index


def test_failed_indexing_is_reported_and_retried(
    client: TestClient, embeddings: FakeEmbeddingProvider
) -> None:
    from localmind.providers.base import ProviderResponseError

    first = upload(client, "first.md", b"# A\n\nwarm up the index")
    until(lambda: indexed(client, first))
    embeddings.fail_next = ProviderResponseError("boom")
    document_id = upload(client, "guide.md", GUIDE)
    until(lambda: indexing(client, document_id).get("indexing_status") == "failed")
    item = indexing(client, document_id)
    assert item["error_code"] == "embedding_failed" and item["error_message"]
    # Processing (extraction) succeeded; only indexing failed.
    assert client.get(f"{API}/documents/{document_id}").json()["status"] == "processed"
    assert client.get(f"{API}/knowledge/status").json()["documents"]["failed"] == 1
    client.post(f"{API}/documents/{document_id}/reindex")
    until(lambda: indexed(client, document_id))


@pytest.fixture
def no_model_client(settings: Settings) -> Iterator[tuple[TestClient, FakeEmbeddingProvider]]:
    provider = FakeEmbeddingProvider(installed=(), delay=0.05)
    app = create_app(
        settings.model_copy(update={"embedding_model": "bge-m3"}),
        provider=FakeProvider(),
        embedding_provider=provider,
    )
    with TestClient(app) as client:
        yield client, provider


def test_model_install_from_the_browser(
    no_model_client: tuple[TestClient, FakeEmbeddingProvider],
) -> None:
    client, _ = no_model_client
    document_id = upload(client, "guide.md", GUIDE)
    until(lambda: indexing(client, document_id).get("indexing_status") == "waiting_for_model")

    model = client.get(f"{API}/embeddings/model").json()
    assert (model["name"], model["state"], model["installed"]) == ("bge-m3", "missing", False)
    assert model["download_size_bytes"] == 1_157_700_000

    search = client.post(f"{API}/knowledge/search", json={"query": "error 502"}).json()
    assert (search["effective_mode"], search["warnings"]) == ("keyword", ["semantic_unavailable"])
    assert search["results"]
    semantic = client.post(f"{API}/knowledge/search", json={"query": "x", "mode": "semantic"})
    assert (semantic.status_code, semantic.json()["error"]["code"]) == (
        503,
        "semantic_search_unavailable",
    )

    started = client.post(f"{API}/embeddings/model/download")
    assert started.status_code == 202
    assert started.json()["state"] == "downloading"
    again = client.post(f"{API}/embeddings/model/download")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "download_in_progress")
    until(lambda: client.get(f"{API}/embeddings/model").json()["state"] == "ready")
    download = client.get(f"{API}/embeddings/model").json()["download"]
    assert (download["status"], download["progress"]) == ("completed", 100)
    until(lambda: indexed(client, document_id))
    assert (
        client.post(f"{API}/knowledge/search", json={"query": "error 502"}).json()["effective_mode"]
        == "hybrid"
    )


def test_failed_download_can_be_retried(
    no_model_client: tuple[TestClient, FakeEmbeddingProvider],
) -> None:
    client, provider = no_model_client
    provider.available = False
    client.post(f"{API}/embeddings/model/download")
    until(lambda: client.get(f"{API}/embeddings/model").json()["download"]["status"] == "failed")
    model = client.get(f"{API}/embeddings/model").json()
    assert model["state"] == "unavailable"
    assert model["download"]["error_code"] == "ai_runtime_unavailable"
    provider.available = True
    assert client.post(f"{API}/embeddings/model/download").status_code == 202
    until(lambda: client.get(f"{API}/embeddings/model").json()["state"] == "ready")


def test_embeddings_survive_restart(settings: Settings) -> None:
    provider = FakeEmbeddingProvider(installed=["fake-embed"])
    with TestClient(create_app(settings, FakeProvider(), provider)) as first:
        document_id = upload(first, "guide.md", GUIDE)
        until(lambda: indexed(first, document_id))
        embedded = len(provider.calls)
    with TestClient(create_app(settings, FakeProvider(), provider)) as second:
        until(lambda: indexed(second, document_id))
        result = second.post(f"{API}/knowledge/search", json={"query": "DEVICE-X200 router"})
        assert result.json()["effective_mode"] == "hybrid"
        assert result.json()["results"]
    # After the restart only the search query was embedded; no chunk was embedded again.
    assert provider.calls[embedded:] == [["DEVICE-X200 router"]]
