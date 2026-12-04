"""Phase 6 processing jobs: overview, pause/resume (kept across restarts), cancel, retry."""

import time

from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider
from tests.test_administration_api import API, TERMINAL, VACATION, document, indexed, until, upload

BROKEN_PDF = b"%PDF-1.4\nthis is not really a PDF\n"


def jobs(client: TestClient) -> dict:  # type: ignore[type-arg]
    return client.get(f"{API}/jobs").json()  # type: ignore[no-any-return]


def test_overview_reports_failures_and_retry(client: TestClient) -> None:
    good = upload(client, "terminal.md", TERMINAL)
    response = client.post(
        f"{API}/documents", files={"file": ("broken.pdf", BROKEN_PDF, "application/pdf")}
    )
    broken = response.json()["id"]
    until(lambda: document(client, broken)["status"] == "failed")
    until(lambda: indexed(client, good))

    overview = jobs(client)
    assert overview["paused"] is False
    assert overview["extraction"]["failed"] == 1
    (job,) = overview["jobs"]
    assert (job["document_id"], job["stage"], job["status"]) == (broken, "extraction", "failed")
    assert job["error_code"] and job["error_message"] and job["filename"] == "broken.pdf"
    assert (overview["indexed_documents"], overview["processed_documents"]) == (1, 1)

    retried = client.post(f"{API}/jobs/retry-failed").json()
    assert retried["extraction"] == 1
    until(lambda: document(client, broken)["status"] == "failed")  # fails again, as it should


def test_pause_holds_new_work_and_resume_continues(client: TestClient) -> None:
    paused = client.post(f"{API}/jobs/pause").json()
    assert paused["paused"] is True
    queued = upload(client, "terminal.md", TERMINAL)
    time.sleep(0.5)
    assert document(client, queued)["status"] == "uploaded"
    (job,) = jobs(client)["jobs"]
    assert (job["stage"], job["status"]) == ("extraction", "queued")

    assert client.post(f"{API}/jobs/resume").json()["paused"] is False
    until(lambda: indexed(client, queued))
    assert jobs(client)["jobs"] == []


def test_pause_also_holds_indexing(client: TestClient) -> None:
    first = upload(client, "terminal.md", TERMINAL)
    until(lambda: indexed(client, first))
    client.post(f"{API}/jobs/pause")
    # A document that is already extracted but not indexed (a reindex request) must wait.
    client.post(f"{API}/knowledge/reindex", json={"rebuild": True})
    time.sleep(0.5)
    statuses = {j["status"] for j in jobs(client)["jobs"] if j["stage"] == "indexing"}
    assert statuses <= {"queued"}
    client.post(f"{API}/jobs/resume")
    until(lambda: not jobs(client)["jobs"])


def test_cancel_queued_jobs(client: TestClient) -> None:
    client.post(f"{API}/jobs/pause")
    a = upload(client, "terminal.md", TERMINAL)
    b = upload(client, "vacation.md", VACATION)
    one = client.post(f"{API}/documents/{a}/cancel")
    assert (one.json()["status"], one.json()["error_code"]) == ("failed", "cancelled")
    again = client.post(f"{API}/documents/{a}/cancel")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "document_not_pending")
    assert client.post(f"{API}/jobs/cancel-queued").json() == {"cancelled": 1}
    overview = jobs(client)
    assert overview["extraction"]["cancelled"] == 2
    assert {j["status"] for j in overview["jobs"]} == {"cancelled"}
    # Cancelled jobs are not retried by "retry failed", but can be retried one by one.
    client.post(f"{API}/jobs/resume")
    assert client.post(f"{API}/jobs/retry-failed").json()["extraction"] == 0
    assert client.post(f"{API}/documents/{b}/retry").status_code == 200
    until(lambda: document(client, b)["status"] == "processed")


def test_paused_state_survives_restart(settings: Settings) -> None:
    def app() -> TestClient:
        return TestClient(
            create_app(
                settings,
                provider=FakeProvider(),
                embedding_provider=FakeEmbeddingProvider(installed=["fake-embed"]),
            )
        )

    with app() as client:
        client.post(f"{API}/jobs/pause")
    with app() as client:
        assert jobs(client)["paused"] is True
        queued = upload(client, "terminal.md", TERMINAL)
        time.sleep(0.3)
        assert document(client, queued)["status"] == "uploaded"
        client.post(f"{API}/jobs/resume")
        until(lambda: document(client, queued)["status"] == "processed")
    with app() as client:
        assert jobs(client)["paused"] is False
