from pathlib import Path

from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.providers.fake import FakeProvider


def test_default_settings_bind_localhost_only() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.host == "127.0.0.1"
    assert "0.0.0.0" not in settings.allowed_hosts  # noqa: S104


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
    app = create_app(settings.model_copy(update={"static_dir": tmp_path}), FakeProvider())
    with TestClient(app) as client:
        assert client.get("/").text == "<html>app</html>"
        assert client.get("/assets/app.js").text == "console.log(1)"
        assert client.get("/conversations/123").text == "<html>app</html>"
        assert client.get("/../secret.txt").text != "secret"
        assert client.get("/api/v1/unknown").status_code == 404
        assert client.get("/api/v1/health").status_code == 200
