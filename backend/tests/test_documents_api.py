import asyncio
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.modules.documents.chunking import ChunkingConfig
from localmind.modules.documents.formats import DocumentFormat
from localmind.modules.documents.pipeline import ProcessedFile, ProcessingFailure, process_file
from localmind.modules.documents.upload import sanitize_filename
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider
from tests.pdf_builder import Bookmark, build_pdf

API = "/api/v1/documents"
PDF = build_pdf(
    [["Deployment guide", "Install with make install."], ["Production", "Use port 8443."]],
    bookmarks=[Bookmark("Deployment guide", 0), Bookmark("Production", 1)],
)
MARKDOWN = "# Руководство\n\n## Установка\n\nКоманда `make install`.\n".encode()


def upload(client: TestClient, name: str, data: bytes, mime: str = "application/octet-stream"):  # type: ignore[no-untyped-def]
    return client.post(API, files={"file": (name, data, mime)})


def wait_done(client: TestClient, document_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        status = client.get(f"{API}/{document_id}/status").json()
        if status["status"] in ("processed", "failed"):
            return client.get(f"{API}/{document_id}").json()  # type: ignore[no-any-return]
        time.sleep(0.05)
    raise AssertionError("processing did not finish")


def documents_dir(settings: Settings) -> Path:
    return settings.resolved_documents_dir()


def test_pdf_upload_is_processed_with_page_and_section_metadata(client: TestClient) -> None:
    response = upload(client, "deployment-guide.pdf", PDF, "application/pdf")
    assert response.status_code == 201
    created = response.json()
    assert created["filename"] == "deployment-guide.pdf"
    assert created["status"] == "uploaded"
    assert created["mime_type"] == "application/pdf"
    assert created["file_size"] == len(PDF)
    assert "storage_path" not in created and "generation" not in created

    document = wait_done(client, created["id"])
    assert (document["status"], document["page_count"]) == ("processed", 2)
    assert document["chunk_count"] == 2
    assert document["processed_at"] is not None
    assert "Install with make install." in document["text_preview"]
    chunks = client.get(f"{API}/{created['id']}/chunks").json()
    assert chunks["total"] == 2
    assert [(c["page_start"], c["section_title"]) for c in chunks["items"]] == [
        (1, "Deployment guide"),
        (2, "Production"),
    ]


def test_markdown_upload_keeps_sections(client: TestClient) -> None:
    created = upload(client, "guide.md", MARKDOWN).json()
    assert created["mime_type"] == "text/markdown"
    assert wait_done(client, created["id"])["status"] == "processed"
    chunk = client.get(f"{API}/{created['id']}/chunks").json()["items"][0]
    assert chunk["section_path"] == ["Руководство", "Установка"]
    assert chunk["page_start"] is None
    assert "`make install`" in chunk["content"]


def test_txt_upload_in_windows_1251(client: TestClient) -> None:
    created = upload(client, "заметки.txt", "Ошибка E-1024: перезапустите сервис.".encode("cp1251"))
    document = wait_done(client, created.json()["id"])
    assert (document["status"], document["filename"]) == ("processed", "заметки.txt")
    assert document["text_preview"] == "Ошибка E-1024: перезапустите сервис."


def test_multiple_uploads_and_listing(client: TestClient) -> None:
    ids = [
        upload(client, f"doc-{i}.md", f"# Doc {i}\n\nText {i}.".encode()).json()["id"]
        for i in range(3)
    ]
    for document_id in ids:
        wait_done(client, document_id)
    listing = client.get(API).json()
    assert [d["id"] for d in listing["items"]] == ids[::-1]
    assert listing["total"] == 3
    assert listing["max_upload_bytes"] == 50 * 1024 * 1024
    assert listing["stats"] == {
        "total": 3,
        "uploaded": 0,
        "processing": 0,
        "processed": 3,
        "failed": 0,
        "disabled": 0,
        "total_bytes": listing["stats"]["total_bytes"],
    }
    assert listing["stats"]["total_bytes"] == sum(d["file_size"] for d in listing["items"])
    page = client.get(API, params={"offset": 1, "limit": 1}).json()
    assert ([d["id"] for d in page["items"]], page["total"]) == ([ids[1]], 3)
    search = client.get(API, params={"q": "DOC-2"}).json()
    assert [d["filename"] for d in search["items"]] == ["doc-2.md"]
    assert search["stats"]["total"] == 3
    assert client.get(API, params={"status": "failed"}).json()["total"] == 0


@pytest.mark.parametrize(
    "name", ["report.docx", "photo.png", "archive.pdf.zip", "README", "notes.TXT.exe"]
)
def test_unsupported_file_type(client: TestClient, settings: Settings, name: str) -> None:
    response = upload(client, name, b"data")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_file_type"
    assert client.get(API).json()["total"] == 0
    assert list((documents_dir(settings) / ".incoming").iterdir()) == []


def test_uppercase_extension_is_accepted(client: TestClient) -> None:
    assert upload(client, "NOTES.TXT", b"Hello.").status_code == 201


@pytest.fixture
def small_client(settings: Settings) -> Iterator[TestClient]:
    small = settings.model_copy(update={"max_upload_mb": 1})
    with TestClient(
        create_app(small, provider=FakeProvider(), embedding_provider=FakeEmbeddingProvider())
    ) as test_client:
        yield test_client


@pytest.mark.parametrize("size", [1024 * 1024 + 1, 3 * 1024 * 1024], ids=["streamed", "declared"])
def test_oversized_file_rejected(small_client: TestClient, settings: Settings, size: int) -> None:
    response = upload(small_client, "big.txt", b"a" * size)
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "file_too_large"
    assert error["details"] == {"max_bytes": 1024 * 1024}
    assert small_client.get(API).json()["total"] == 0
    assert list((documents_dir(settings) / ".incoming").iterdir()) == []


def test_file_at_the_limit_is_accepted(small_client: TestClient) -> None:
    assert upload(small_client, "big.txt", b"a" * (1024 * 1024)).status_code == 201


def test_duplicate_file_rejected(client: TestClient) -> None:
    first = upload(client, "guide.md", MARKDOWN).json()
    response = upload(client, "copy-of-guide.md", MARKDOWN)
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "document_duplicate"
    assert error["details"] == {"document_id": first["id"], "filename": "guide.md"}
    assert client.get(API).json()["total"] == 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/evil.md", "evil.md"),
        ("..\\..\\Windows\\win.md", "win.md"),
        ("C:\\Users\\me\\notes.md", "notes.md"),
        ("bad<name>|?.md", "badname.md"),
    ],
)
def test_unsafe_filenames_are_neutralised(
    client: TestClient, settings: Settings, raw: str, expected: str
) -> None:
    created = upload(client, raw, f"# {expected}\n\ntext".encode())
    assert created.status_code == 201
    assert created.json()["filename"] == expected
    root = documents_dir(settings)
    stored = [p for p in root.rglob("*") if p.is_file()]
    assert [p.name for p in stored] == ["original.md"]
    assert stored[0].parent.name == created.json()["id"]
    assert not (root.parent / "etc").exists()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("bad\x00na\x1fme.md", "badname.md"),
        ("  .hidden.md. ", "hidden.md"),
        ("Re\u0301sume\u0301.pdf", "R\u00e9sum\u00e9.pdf"),
        ("x" * 300 + ".pdf", "x" * 251 + ".pdf"),
        ("..", ""),
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_filename_without_a_name_rejected(client: TestClient) -> None:
    response = upload(client, "../..", b"text")
    assert response.json()["error"]["code"] == "invalid_filename"


def test_content_must_match_the_extension(client: TestClient) -> None:
    response = upload(client, "fake.pdf", b"just some text")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_file_content"
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(100)
    assert upload(client, "image.md", png).json()["error"]["code"] == "invalid_file_content"


def test_empty_file_rejected(client: TestClient) -> None:
    response = upload(client, "empty.txt", b"")
    assert (response.status_code, response.json()["error"]["code"]) == (400, "file_empty")


def test_corrupted_pdf_fails_processing_and_can_be_retried(client: TestClient) -> None:
    created = upload(client, "manual.pdf", b"%PDF-1.7\n" + bytes(range(256)) * 4).json()
    failed = wait_done(client, created["id"])
    assert (failed["status"], failed["error_code"]) == ("failed", "pdf_corrupted")
    assert failed["error_message"]

    retried = client.post(f"{API}/{created['id']}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == "uploaded"
    assert wait_done(client, created["id"])["error_code"] == "pdf_corrupted"


def test_password_protected_and_scanned_pdfs_fail_with_clear_codes(client: TestClient) -> None:
    secret = upload(client, "secret.pdf", build_pdf([["x"]], user_password="pw")).json()
    scanned = upload(client, "scan.pdf", build_pdf([None])).json()
    assert wait_done(client, secret["id"])["error_code"] == "pdf_encrypted"
    assert wait_done(client, scanned["id"])["error_code"] == "ocr_required"


def test_retry_requires_a_failed_document(client: TestClient) -> None:
    created = upload(client, "guide.md", MARKDOWN).json()
    wait_done(client, created["id"])
    response = client.post(f"{API}/{created['id']}/retry")
    assert (response.status_code, response.json()["error"]["code"]) == (409, "document_not_failed")


def test_reprocess_replaces_chunks(client: TestClient) -> None:
    created = upload(client, "deployment-guide.pdf", PDF).json()
    before = (
        client.get(f"{API}/{created['id']}/chunks").json()
        if wait_done(client, created["id"])
        else {}
    )
    response = client.post(f"{API}/{created['id']}/reprocess")
    assert response.status_code == 200
    assert response.json()["status"] == "uploaded"
    assert response.json()["chunk_count"] == 0
    assert wait_done(client, created["id"])["status"] == "processed"
    after = client.get(f"{API}/{created['id']}/chunks").json()
    assert after["total"] == before["total"]
    assert [c["content"] for c in after["items"]] == [c["content"] for c in before["items"]]


def test_delete_removes_document_chunks_and_file(client: TestClient, settings: Settings) -> None:
    created = upload(client, "guide.md", MARKDOWN).json()
    wait_done(client, created["id"])
    assert (documents_dir(settings) / created["id"]).is_dir()
    assert client.delete(f"{API}/{created['id']}").status_code == 204
    assert not (documents_dir(settings) / created["id"]).exists()
    for path in ("", "/status", "/chunks"):
        response = client.get(f"{API}/{created['id']}{path}")
        assert (response.status_code, response.json()["error"]["code"]) == (
            404,
            "document_not_found",
        )
    assert client.delete(f"{API}/{created['id']}").status_code == 404
    # The same file can be uploaded again after deletion.
    assert upload(client, "guide.md", MARKDOWN).status_code == 201


def test_invalid_parameters(client: TestClient) -> None:
    assert client.get(f"{API}/not-an-id").status_code == 422
    assert client.get(f"{API}/{'a' * 32}").status_code == 404
    assert client.get(API, params={"limit": 201}).status_code == 422
    assert client.get(API, params={"status": "done"}).status_code == 422
    assert client.post(f"{API}/{'a' * 32}/retry").json()["error"]["code"] == "document_not_found"


def test_malformed_uploads(client: TestClient) -> None:
    not_multipart = client.post(API, content=b"text", headers={"Content-Type": "text/plain"})
    assert (not_multipart.status_code, not_multipart.json()["error"]["code"]) == (
        415,
        "invalid_upload",
    )
    no_file = client.post(API, data={"note": "hi"}, files={"other": ("", b"")})
    assert no_file.status_code == 400
    wrong_field = client.post(API, files={"upload": ("a.md", b"text", "text/markdown")})
    assert wrong_field.json()["error"]["code"] == "invalid_upload"
    two = client.post(
        API,
        files=[
            ("file", ("a.md", b"one", "text/markdown")),
            ("file", ("b.md", b"two", "text/markdown")),
        ],
    )
    assert two.json()["error"]["code"] == "too_many_files"
    assert client.get(API).json()["total"] == 0


def test_cross_origin_upload_rejected(client: TestClient) -> None:
    response = client.post(
        API,
        files={"file": ("a.md", b"# x", "text/markdown")},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert client.get(API).json()["total"] == 0


def test_documents_and_chunks_survive_restart(settings: Settings) -> None:
    with TestClient(
        create_app(settings, provider=FakeProvider(), embedding_provider=FakeEmbeddingProvider())
    ) as first:
        created = upload(first, "guide.md", MARKDOWN).json()
        wait_done(first, created["id"])
        chunks = first.get(f"{API}/{created['id']}/chunks").json()
    with TestClient(
        create_app(settings, provider=FakeProvider(), embedding_provider=FakeEmbeddingProvider())
    ) as second:
        document = second.get(f"{API}/{created['id']}").json()
        assert (document["status"], document["filename"]) == ("processed", "guide.md")
        assert second.get(f"{API}/{created['id']}/chunks").json() == chunks


def test_chat_is_not_blocked_while_a_document_is_processing(client: TestClient) -> None:
    started = asyncio.Event()

    async def slow(
        path: Path, fmt: DocumentFormat, config: ChunkingConfig, time_limit: float
    ) -> ProcessedFile | ProcessingFailure:
        started.set()
        await asyncio.sleep(3)
        return ProcessingFailure("processing_timeout", "slow")

    processor = client.app.state.documents.processor  # type: ignore[attr-defined]
    processor._runner = slow
    created = upload(client, "guide.md", MARKDOWN).json()
    deadline = time.monotonic() + 5
    while client.get(f"{API}/{created['id']}/status").json()["status"] != "processing":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    began = time.monotonic()
    chat = client.post("/api/v1/chat/stream", json={"client_message_id": "c1", "message": "Hi"})
    assert chat.status_code == 200
    assert "event: done" in chat.text
    assert time.monotonic() - began < 1
    assert client.get(API).json()["stats"]["processing"] == 1
    # Deleting a document while it is processing stops the job.
    assert client.delete(f"{API}/{created['id']}").status_code == 204
    assert not processor.is_running(created["id"])


def test_processing_makes_no_network_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    config = ChunkingConfig()
    for name, data, fmt in [
        ("a.pdf", PDF, "pdf"),
        ("a.md", MARKDOWN, "markdown"),
        ("a.txt", b"plain text", "text"),
    ]:
        path = Path(pytest.importorskip("tempfile").mkdtemp()) / name
        path.write_bytes(data)
        result = process_file(path, fmt, config)  # type: ignore[arg-type]
        assert isinstance(result, ProcessedFile)


def test_original_file_is_served_inline_without_paths(client: TestClient) -> None:
    created = upload(client, "deployment-guide.pdf", PDF, "application/pdf").json()
    response = client.get(f"{API}/{created['id']}/file")
    assert response.status_code == 200
    assert response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("inline;")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "storage" not in response.headers.get("content-disposition", "")


def test_text_files_are_served_as_inert_text(client: TestClient) -> None:
    html_like = b"# Guide\n\n<script>alert(1)</script>"
    created = upload(client, "руководство.md", html_like).json()
    response = client.get(f"{API}/{created['id']}/file")
    assert response.content == html_like
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert "sandbox" in response.headers["content-security-policy"]
    assert "filename*=utf-8''" in response.headers["content-disposition"].lower()


def test_file_of_deleted_or_unknown_document(client: TestClient, settings: Settings) -> None:
    created = upload(client, "guide.md", MARKDOWN).json()
    (documents_dir(settings) / created["id"] / "original.md").unlink()
    assert client.get(f"{API}/{created['id']}/file").json()["error"]["code"] == "file_missing"
    client.delete(f"{API}/{created['id']}")
    assert client.get(f"{API}/{created['id']}/file").status_code == 404
    assert client.get(f"{API}/../../etc/passwd/file").status_code == 404
