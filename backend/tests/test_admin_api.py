"""Phase 6 dashboard, system diagnostics and repairs."""

import os
import shutil
import time
from pathlib import Path

from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.providers.fake import FakeProvider
from tests.test_administration_api import (
    API,
    TERMINAL,
    assistant_body,
    create_collection,
    indexed,
    until,
    upload,
)


def overview(client: TestClient) -> dict:  # type: ignore[type-arg]
    return client.get(f"{API}/admin/overview").json()  # type: ignore[no-any-return]


def codes(report: dict) -> set[str]:  # type: ignore[type-arg]
    return {issue["code"] for issue in report["issues"]}


def test_overview_of_an_empty_installation(client: TestClient) -> None:
    report = overview(client)
    assert report["health"] == "good"
    assert codes(report) == {"knowledge_base_empty"}  # informational only
    assert report["documents"]["total"] == 0 and report["assistants"] == 1
    assert report["runtime"]["available"] is True
    assert report["runtime"]["chat_model_status"] == "ok"
    assert report["knowledge"]["model"]["state"] in ("ready", "checking")


def test_overview_counts_and_issues(client: TestClient, fake: FakeProvider) -> None:
    doc = upload(client, "terminal.md", TERMINAL)
    until(lambda: indexed(client, doc))
    empty = create_collection(client, "Empty")
    client.post(f"{API}/assistants", json=assistant_body(collection_ids=[empty]))
    client.post(f"{API}/jobs/pause")
    report = overview(client)
    assert report["documents"]["processed"] == 1 and report["collections"] == 1
    assert report["jobs"]["indexed_documents"] == 1 and report["jobs"]["paused"] is True
    assert report["storage_bytes"] > len(TERMINAL)
    assert {"processing_paused", "assistant_without_documents"} <= codes(report)
    assert report["health"] == "attention"

    fake.available = False
    down = overview(client)
    assert down["health"] == "problem" and "ai_runtime_unavailable" in codes(down)


def test_missing_chat_model_is_a_problem(client: TestClient, fake: FakeProvider) -> None:
    fake.models = []
    report = overview(client)
    assert (report["health"], report["runtime"]["chat_model_status"]) == (
        "problem",
        "not_installed",
    )
    assert "chat_model_missing" in codes(report)


def test_diagnostics_and_integrity_check(client: TestClient) -> None:
    doc = upload(client, "terminal.md", TERMINAL)
    until(lambda: indexed(client, doc))
    report = client.get(f"{API}/system/diagnostics").json()
    database = report["database"]
    assert database["consistent"] is True and database["integrity"] is None
    assert database["schema_version"] == 5
    assert database["vector_rows"] == database["active_index_embeddings"] > 0
    assert report["documents_bytes"] >= len(TERMINAL)
    resources = report["resources"]
    assert resources["platform"] and resources["memory_total_bytes"] > 0
    assert resources["disk_free_bytes"] > 0
    checked = client.post(f"{API}/system/checks").json()
    assert checked["database"]["integrity"] == ["ok"]


def test_repairs(client: TestClient, settings: Settings) -> None:
    doc = upload(client, "terminal.md", TERMINAL)
    until(lambda: indexed(client, doc))
    database = client.app.state.database  # type: ignore[attr-defined]
    with database.transaction() as conn:
        conn.execute("DELETE FROM chunk_search")
    report = client.get(f"{API}/system/diagnostics").json()
    assert report["database"]["keyword_missing"] > 0 and report["database"]["consistent"] is False
    assert "indexes_inconsistent" in codes(report)
    fixed = client.post(f"{API}/system/repair", json={"action": "rebuild_keyword_index"}).json()
    assert fixed["count"] > 0
    assert client.get(f"{API}/system/diagnostics").json()["database"]["consistent"] is True
    search = client.post(f"{API}/knowledge/search", json={"query": "E-502", "mode": "keyword"})
    assert search.json()["results"]

    rebuilt = client.post(f"{API}/system/repair", json={"action": "rebuild_vector_index"}).json()
    assert rebuilt["count"] > 0

    # A folder left behind by a deleted document (old enough not to be an upload in progress).
    leftover = settings.resolved_documents_dir() / ("a" * 32)
    leftover.mkdir()
    (leftover / "original.md").write_text("x")
    old = time.time() - 3600
    os.utime(leftover, (old, old))
    assert "leftover_files" in codes(client.get(f"{API}/system/diagnostics").json())
    removed = client.post(f"{API}/system/repair", json={"action": "remove_leftover_files"})
    assert removed.json()["count"] == 1 and not leftover.exists()


def test_missing_original_file_is_reported(client: TestClient, settings: Settings) -> None:
    doc = upload(client, "terminal.md", TERMINAL)
    until(lambda: indexed(client, doc))
    shutil.rmtree(Path(settings.resolved_documents_dir()) / doc)
    report = client.get(f"{API}/system/diagnostics").json()
    assert report["database"]["documents_without_file"] == [doc]
    assert report["health"] == "problem" and "files_missing" in codes(report)


def test_repair_rejects_unknown_actions(client: TestClient) -> None:
    assert client.post(f"{API}/system/repair", json={"action": "format_disk"}).status_code == 422


def test_compact_database_returns_unused_space(client: TestClient) -> None:
    database = client.app.state.database  # type: ignore[attr-defined]
    with database.transaction() as conn:
        conn.execute("CREATE TABLE filler (data BLOB)")
        conn.executemany("INSERT INTO filler VALUES (zeroblob(1048576))", [()] * 120)
    with database.transaction() as conn:
        conn.execute("DROP TABLE filler")
    report = client.get(f"{API}/system/diagnostics").json()
    assert report["database"]["reclaimable_bytes"] > 100 * 1024**2
    assert "database_reclaimable" in codes(report)
    compacted = client.post(f"{API}/system/repair", json={"action": "compact_database"}).json()
    assert compacted["count"] > 100 * 1024**2
    after = client.get(f"{API}/system/diagnostics").json()
    assert after["database"]["reclaimable_bytes"] < 1024**2
    assert client.get(f"{API}/jobs").json()["paused"] is False  # processing resumed
