from pathlib import Path

import pytest
from pydantic import ValidationError

from localmind.core.config import Settings
from localmind.core.tokens import count_tokens


def test_document_defaults() -> None:
    settings = Settings(_env_file=None, data_dir=Path("/data"))
    assert settings.max_upload_bytes == 50 * 1024 * 1024
    assert (settings.chunk_target_tokens, settings.chunk_overlap_tokens) == (400, 50)
    assert settings.chunk_max_tokens == 512
    assert settings.processing_concurrency == 1
    assert settings.resolved_documents_dir() == Path("/data/documents")


def test_documents_dir_can_be_configured() -> None:
    settings = Settings(_env_file=None, data_dir=Path("/data"), documents_dir=Path("/docs"))
    assert settings.resolved_documents_dir() == Path("/docs")


@pytest.mark.parametrize(
    ("target", "overlap", "maximum"), [(400, 400, 512), (600, 50, 512), (100, 200, 512)]
)
def test_inconsistent_chunk_sizes_are_rejected(target: int, overlap: int, maximum: int) -> None:
    with pytest.raises(ValidationError, match="chunk_overlap_tokens"):
        Settings(
            _env_file=None,
            chunk_target_tokens=target,
            chunk_overlap_tokens=overlap,
            chunk_max_tokens=maximum,
        )


def test_count_tokens_has_no_message_overhead() -> None:
    assert count_tokens("") == 0
    assert count_tokens("a" * 400) == 100
    assert count_tokens("я" * 400) == 160
    assert count_tokens("学" * 10) == 10
