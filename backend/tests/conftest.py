from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from localmind.core.config import Settings
from localmind.main import create_app
from localmind.providers.fake import FakeProvider
from localmind.providers.fake_embeddings import FakeEmbeddingProvider


@pytest.fixture
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    return Settings(
        _env_file=None,
        allowed_hosts=["testserver", "127.0.0.1", "localhost"],
        default_model="fake-model:latest",
        system_prompt="SYSTEM",
        context_window=1024,
        max_response_tokens=256,
        # Never pick up a developer's locally built frontend in tests.
        static_dir=tmp_path_factory.mktemp("no-static"),
        data_dir=tmp_path_factory.mktemp("data"),
        embedding_model="fake-embed",
    )


@pytest.fixture
def fake() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def embeddings() -> FakeEmbeddingProvider:
    return FakeEmbeddingProvider(installed=["fake-embed"])


@pytest.fixture
def client(
    settings: Settings, fake: FakeProvider, embeddings: FakeEmbeddingProvider
) -> Iterator[TestClient]:
    with TestClient(
        create_app(settings, provider=fake, embedding_provider=embeddings)
    ) as test_client:
        yield test_client
