import os
import sys
from pathlib import Path

import pytest

from localmind.modules.documents.storage import (
    INCOMING_DIR,
    DocumentStorage,
    FileTooLargeError,
    new_document_id,
)


@pytest.fixture
def storage(tmp_path: Path) -> DocumentStorage:
    return DocumentStorage(tmp_path / "documents")


def test_incoming_file_is_hashed_and_stored_under_generated_name(
    storage: DocumentStorage,
) -> None:
    document_id = new_document_id()
    with storage.incoming(max_bytes=100) as incoming:
        incoming.write(b"hello ")
        incoming.write(b"world")
        relative = storage.store(incoming, document_id, ".md")
    assert relative == f"{document_id}/original.md"
    assert storage.read(relative) == b"hello world"
    assert incoming.size == 11
    assert incoming.head == b"hello world"
    assert incoming.checksum == ("b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9")
    assert list((storage.root / INCOMING_DIR).iterdir()) == []


def test_oversized_upload_is_rejected_and_removed(storage: DocumentStorage) -> None:
    with pytest.raises(FileTooLargeError), storage.incoming(max_bytes=10) as incoming:
        incoming.write(b"x" * 6)
        incoming.write(b"x" * 6)
    assert list((storage.root / INCOMING_DIR).iterdir()) == []


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_files_and_folders_are_private(storage: DocumentStorage) -> None:
    document_id = new_document_id()
    with storage.incoming(max_bytes=100) as incoming:
        incoming.write(b"data")
        relative = storage.store(incoming, document_id, ".txt")
    assert storage.root.stat().st_mode & 0o777 == 0o700
    assert (storage.root / document_id).stat().st_mode & 0o777 == 0o700
    assert os.stat(storage.path(relative)).st_mode & 0o777 == 0o600


@pytest.mark.parametrize("relative", ["../outside.txt", "/etc/passwd", "a/../../x"])
def test_paths_outside_the_root_are_refused(storage: DocumentStorage, relative: str) -> None:
    with pytest.raises(ValueError):
        storage.path(relative)


@pytest.mark.parametrize("document_id", ["../..", "abc", "A" * 32, "..%2f"])
def test_invalid_document_ids_are_refused(storage: DocumentStorage, document_id: str) -> None:
    with pytest.raises(ValueError):
        storage.delete(document_id)


def test_delete_and_sweep(storage: DocumentStorage) -> None:
    kept, orphan, deleted = new_document_id(), new_document_id(), new_document_id()
    for document_id in (kept, orphan, deleted):
        with storage.incoming(max_bytes=100) as incoming:
            incoming.write(document_id.encode())
            storage.store(incoming, document_id, ".txt")
    assert storage.delete(deleted)
    assert storage.delete(deleted)  # already gone is fine
    leftover = storage.incoming(max_bytes=100)
    leftover.close()
    (storage.root / "not-a-document").mkdir()

    assert storage.sweep({kept}) == 2
    assert sorted(p.name for p in storage.root.iterdir()) == sorted(
        [INCOMING_DIR, kept, "not-a-document"]
    )
    assert list((storage.root / INCOMING_DIR).iterdir()) == []
