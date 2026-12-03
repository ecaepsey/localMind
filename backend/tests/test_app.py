from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider


def test_default_settings_bind_localhost_only() -> None:
    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert "0.0.0.0" not in settings.allowed_hosts


def test_foreign_host_header_is_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Host": "attacker.example"})
    assert response.status_code == 400


def test_no_permissive_cors(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_serves_frontend_with_spa_fallback(settings: Settings, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>app</html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("secret")
    app = create_app(
        settings.model_copy(update={"static_dir": tmp_path}),
        FakeProvider(),
        FakeEmbeddingProvider(),
    )
    with TestClient(app) as client:
        assert client.get("/").text == "<html>app</html>"
        assert client.get("/assets/app.js").text == "console.log(1)"
        assert client.get("/conversations/123").text == "<html>app</html>"
        assert client.get("/../secret.txt").text != "secret"
        assert client.get("/api/v1/unknown").status_code == 404
        assert client.get("/api/v1/health").status_code == 200


ASSISTANT = {"name": "", "system_prompt": "", "responsibilities": [], "response_rules": []}


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://testserver.evil.example", "null", "http://testserver:9"],
)
def test_cross_origin_state_change_is_rejected(client: TestClient, origin: str) -> None:
    before = client.get("/api/v1/assistant").json()
    response = client.put("/api/v1/assistant", json=ASSISTANT, headers={"Origin": origin})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "cross_origin_request"
    assert client.get("/api/v1/assistant").json() == before


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://testserver"}])
def test_same_origin_or_no_origin_state_change_is_allowed(
    client: TestClient, headers: dict[str, str]
) -> None:
    assert client.put("/api/v1/assistant", json=ASSISTANT, headers=headers).status_code == 200


def test_cross_origin_read_is_not_blocked_by_origin_check(client: TestClient) -> None:
    # Reads are protected by the browser's same-origin policy (no CORS headers are sent).
    response = client.get("/api/v1/health", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200


def test_cross_origin_multipart_post_is_rejected(client: TestClient) -> None:
    # The kind of request a hostile page can send without a preflight.
    response = client.post(
        "/api/v1/chat/stream",
        files={"file": ("a.txt", b"x", "text/plain")},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
