"""Phase 7 setup wizard: hardware recommendation, saved progress, preparation flow."""

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from localmind.db import Database
from localmind.modules.setup.hardware import Gpu, Hardware
from localmind.modules.setup.recommend import GB, recommend
from localmind.modules.setup.state import SetupRepository
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider

API = "/api/v1"


def machine(
    memory_gb: float, *, disk_gb: float = 200, gpu: bool = True, arch: str = "x64"
) -> Hardware:
    return Hardware(
        os="windows",
        os_version="11",
        architecture=arch,
        cpu="Test CPU",
        cpu_cores=8,
        memory_total_bytes=int(memory_gb * GB),
        memory_available_bytes=int(memory_gb * GB / 2),
        disk_free_bytes=int(disk_gb * GB),
        gpus=[Gpu("GeForce RTX 3060", 12 * GB, "nvidia")] if gpu else [],
    )


@pytest.mark.parametrize(
    ("memory", "installed", "expected", "warnings"),
    [
        (3, [], "qwen3:0.6b", {"memory_insufficient"}),
        (6, [], "qwen3:0.6b", {"memory_low"}),
        (8, [], "qwen3:1.7b", set()),
        (32, [], "qwen3:1.7b", set()),  # 4b is experimental: offered, never recommended
        (32, ["qwen3:0.6b"], "qwen3:0.6b", {"memory_low"}),  # reuse instead of downloading
        (32, ["qwen3:1.7b", "qwen3:0.6b:latest"], "qwen3:1.7b", set()),
        (6, ["qwen3:1.7b"], "qwen3:0.6b", {"memory_low"}),  # installed but too big: not reused
    ],
)
def test_recommendation(
    memory: float, installed: list[str], expected: str, warnings: set[str]
) -> None:
    result = recommend(machine(memory), installed, runtime_installed=True)
    assert result.chat_model == expected
    assert set(result.warnings) == warnings
    assert [o.name for o in result.options] == ["qwen3:0.6b", "qwen3:1.7b", "qwen3:4b"]


def test_recommendation_warnings_for_disk_gpu_and_architecture() -> None:
    result = recommend(machine(16, disk_gb=3, gpu=False, arch="arm64"), [], runtime_installed=False)
    assert {"disk_low", "cpu_only", "architecture_unsupported"} <= set(result.warnings)
    assert result.download_bytes > 2 * GB  # chat model and search model
    reused = recommend(machine(16), ["qwen3:1.7b", "bge-m3:latest"], runtime_installed=True)
    assert reused.download_bytes == 0 and reused.installed == ["bge-m3", "qwen3:1.7b"]


def test_existing_installations_skip_the_wizard(tmp_path: Any) -> None:
    db = Database(tmp_path / "localmind.db")
    db.initialize()
    repo = SetupRepository(db)
    assert (repo.get().completed, repo.get().step) == (False, "welcome")
    with db.transaction() as conn:
        conn.execute("INSERT INTO business_profile VALUES (1, 'Acme', '', '', 'English')")
    assert repo.get().completed  # configured before Phase 7
    repo.update(step="model", completed=False)
    assert (repo.get().step, repo.get().completed) == ("model", False)


def status(client: TestClient) -> dict[str, Any]:
    return client.get(f"{API}/setup/status").json()  # type: ignore[no-any-return]


def until(condition: Any, seconds: float = 15) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def test_wizard_flow(
    client: TestClient, embeddings: FakeEmbeddingProvider, fake: FakeProvider
) -> None:
    first = status(client)
    assert (first["completed"], first["step"]) == (False, "welcome")
    assert client.get(f"{API}/setup/state").json() == {"completed": False, "step": "welcome"}
    assert first["hardware"]["memory_total_bytes"] > 0
    assert first["runtime"]["state"] == "unmanaged" and first["runtime"]["reachable"]
    assert first["recommendation"]["chat_model"] in {"qwen3:0.6b", "qwen3:1.7b"}

    # Progress is saved after each step (resume after a closed browser or a restart).
    assert client.put(f"{API}/setup/step", json={"step": "model"}).status_code == 204
    assert status(client)["step"] == "model"

    refused = client.post(f"{API}/setup/model", json={"model": "llama-unknown"})
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "model_not_offered")
    chosen = client.post(f"{API}/setup/model", json={"model": "qwen3:0.6b"}).json()
    assert chosen["chat_model"]["name"] == "qwen3:0.6b" and not chosen["chat_model"]["installed"]

    # Downloads the chat model and the search model, then reports ready.
    assert client.post(f"{API}/setup/prepare").status_code == 202
    until(lambda: status(client)["ready"])
    ready = status(client)
    assert ready["chat_model"]["installed"] and ready["embedding_model"]["installed"]
    assert "qwen3:0.6b" in embeddings.installed

    # Chat uses the chosen model from now on.
    client.put(f"{API}/assistant/knowledge", json={
        "mode": "general", "top_k": 5, "retrieval_mode": "hybrid", "min_similarity": None,
        "knowledge_budget_tokens": None, "strict_citations": False,
    })  # fmt: skip
    response = client.post(f"{API}/chat/stream", json={"client_message_id": "s1", "message": "Hi"})
    assert '"model": "qwen3:0.6b"' in response.text or '"model":"qwen3:0.6b"' in response.text

    done = client.post(f"{API}/setup/complete").json()
    assert (done["completed"], done["step"]) == (True, "ready")


def test_preparation_failure_and_retry(
    client: TestClient, embeddings: FakeEmbeddingProvider
) -> None:
    embeddings.available = False
    client.post(f"{API}/setup/prepare")
    until(lambda: status(client)["error_code"] is not None or not status(client)["preparing"], 5)
    embeddings.available = True
    client.post(f"{API}/setup/prepare")
    until(lambda: status(client)["ready"])
    assert status(client)["error_code"] is None


def test_cancel_preparation(client: TestClient) -> None:
    client.post(f"{API}/setup/prepare")
    cancelled = client.post(f"{API}/setup/cancel").json()
    assert cancelled["preparing"] is False and cancelled["error_code"] == "setup_cancelled"


def test_desktop_endpoints_in_development(client: TestClient) -> None:
    info = client.get(f"{API}/system/desktop").json()
    assert (info["managed"], info["autostart_supported"], info["autostart_enabled"]) == (
        False,
        False,
        False,
    )
    refused = client.post(f"{API}/system/shutdown")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "shutdown_unavailable")
    autostart = client.put(f"{API}/system/autostart", json={"enabled": True})
    assert autostart.json()["error"]["code"] == "autostart_unsupported"
