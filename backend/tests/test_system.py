from fastapi.testclient import TestClient

from localmind import __version__
from localmind.modules.system.router import normalize_model_name
from localmind.providers.fake import FakeProvider


def test_health_ok(client: TestClient) -> None:
    body = client.get("/api/v1/health").json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert body["components"]["ai_runtime"] == {"status": "ok", "version": "fake", "detail": None}
    assert body["components"]["active_model"] == {"name": "fake-model:latest", "status": "ok"}


def test_health_degraded_when_runtime_down(client: TestClient, fake: FakeProvider) -> None:
    fake.available = False
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["components"]["ai_runtime"]["status"] == "unavailable"
    assert body["components"]["active_model"]["status"] == "unknown"


def test_health_reports_missing_model(client: TestClient, fake: FakeProvider) -> None:
    fake.models = ("other:latest",)
    body = client.get("/api/v1/health").json()
    assert body["status"] == "degraded"
    assert body["components"]["active_model"]["status"] == "not_installed"


def test_models_lists_installed(client: TestClient) -> None:
    body = client.get("/api/v1/models").json()
    assert body["active"] == "fake-model:latest"
    assert [m["id"] for m in body["models"]] == ["fake-model:latest"]


def test_models_runtime_down_returns_503(client: TestClient, fake: FakeProvider) -> None:
    fake.available = False
    response = client.get("/api/v1/models")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ai_runtime_unavailable"


def test_normalize_model_name() -> None:
    assert normalize_model_name("qwen3") == "qwen3:latest"
    assert normalize_model_name("qwen3:1.7b") == "qwen3:1.7b"
