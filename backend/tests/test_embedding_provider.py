import json
from collections.abc import Callable

import httpx
import pytest

from localmind.providers.base import ModelNotFound, ProviderResponseError, ProviderUnavailable
from localmind.providers.embeddings import InvalidEmbeddingError, validate_embeddings
from localmind.providers.fake_embeddings import FakeEmbeddingProvider, fake_vector
from localmind.providers.ollama_embeddings import OllamaEmbeddingProvider, full_model_name


def provider_for(
    handler: Callable[[httpx.Request], httpx.Response], **kwargs: object
) -> OllamaEmbeddingProvider:
    return OllamaEmbeddingProvider(
        "http://ollama.test",
        transport=httpx.MockTransport(handler),
        **kwargs,  # type: ignore[arg-type]
    )


def embed_response(vectors: object) -> httpx.Response:
    return httpx.Response(200, json={"model": "bge-m3", "embeddings": vectors})


async def test_batch_sends_all_texts_and_keep_alive() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/embed"
        seen.update(json.loads(request.content))
        return embed_response([[0.1, 0.2], [0.3, 0.4]])

    provider = provider_for(handler, keep_alive="30s")
    assert await provider.embed_batch(["a", "б"], "bge-m3") == [[0.1, 0.2], [0.3, 0.4]]
    assert seen == {"model": "bge-m3", "input": ["a", "б"], "truncate": True, "keep_alive": "30s"}


async def test_single_embedding() -> None:
    provider = provider_for(lambda r: embed_response([[1, 0, 0]]))
    assert await provider.embed("text", "bge-m3") == [1.0, 0.0, 0.0]


async def test_empty_batch_makes_no_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert await provider_for(handler).embed_batch([], "bge-m3") == []


@pytest.mark.parametrize(
    "vectors",
    [
        None,
        "x",
        [[0.1]],
        [[0.1], [0.2], [0.3]],
        [[0.1, 0.2], [0.3]],
        [[]],
        [["a", "b"], [1, 2]],
        [[True], [1.0]],
    ],
    ids=["missing", "string", "too-few", "too-many", "mixed-dims", "empty", "non-numeric", "bool"],
)
async def test_invalid_responses_are_rejected(vectors: object) -> None:
    provider = provider_for(lambda r: embed_response(vectors))
    with pytest.raises(InvalidEmbeddingError):
        await provider.embed_batch(["a", "b"], "bge-m3")


async def test_nan_is_rejected() -> None:
    provider = provider_for(lambda r: httpx.Response(200, content=b'{"embeddings": [[NaN, 1.0]]}'))
    with pytest.raises(InvalidEmbeddingError, match="NaN"):
        await provider.embed("a", "bge-m3")


def test_expected_dimension_is_enforced() -> None:
    assert validate_embeddings([[1, 2, 3]], 1, dimension=3) == [[1.0, 2.0, 3.0]]
    with pytest.raises(InvalidEmbeddingError, match="dimension 3 does not match the expected 1024"):
        validate_embeddings([[1, 2, 3]], 1, dimension=1024)


async def test_missing_model() -> None:
    provider = provider_for(
        lambda r: httpx.Response(
            404, json={"error": 'model "bge-m3" not found, try pulling it first'}
        )
    )
    with pytest.raises(ModelNotFound) as exc_info:
        await provider.embed("a", "bge-m3")
    assert exc_info.value.model == "bge-m3"


async def test_model_without_embedding_support() -> None:
    provider = provider_for(
        lambda r: httpx.Response(400, json={"error": '"qwen3" does not support embeddings'})
    )
    with pytest.raises(ProviderResponseError, match="does not support embeddings"):
        await provider.embed("a", "qwen3:1.7b")


async def test_runtime_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    provider = provider_for(handler)
    with pytest.raises(ProviderUnavailable):
        await provider.embed("a", "bge-m3")
    assert not (await provider.health_check()).available


async def test_timeout_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderResponseError, match="did not respond in time"):
        await provider_for(handler).embed("a", "bge-m3")


async def test_model_info_matches_untagged_names() -> None:
    tags = {
        "models": [
            {"name": "qwen3:1.7b", "digest": "aaa", "size": 1},
            {
                "name": "bge-m3:latest",
                "digest": "bbb",
                "size": 1157,
                "details": {"parameter_size": "566.70M"},
            },
        ]
    }
    provider = provider_for(lambda r: httpx.Response(200, json=tags))
    info = await provider.get_model_info("bge-m3")
    assert (info.installed, info.digest, info.size_bytes, info.parameter_size) == (
        True,
        "bbb",
        1157,
        "566.70M",
    )
    assert not (await provider.get_model_info("nomic-embed-text")).installed
    assert full_model_name("bge-m3") == "bge-m3:latest"
    assert full_model_name("library/bge-m3:567m") == "library/bge-m3:567m"
    assert full_model_name("host:5000/ns/model") == "host:5000/ns/model:latest"


def ndjson(*objects: dict[str, object]) -> bytes:
    return b"".join(json.dumps(o).encode() + b"\n" for o in objects)


async def test_pull_reports_progress_until_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content) == {"model": "bge-m3", "stream": True}
        return httpx.Response(
            200,
            content=ndjson(
                {"status": "pulling manifest"},
                {"status": "pulling abc", "digest": "abc", "total": 100, "completed": 40},
                {"status": "verifying sha256 digest"},
                {"status": "success"},
            ),
        )

    progress = [p async for p in provider_for(handler).pull_model("bge-m3")]
    assert [(p.status, p.completed, p.total) for p in progress] == [
        ("pulling manifest", None, None),
        ("pulling abc", 40, 100),
        ("verifying sha256 digest", None, None),
        ("success", None, None),
    ]


async def test_pull_errors() -> None:
    unknown = provider_for(
        lambda r: httpx.Response(
            200, content=ndjson({"error": "pull model manifest: file does not exist"})
        )
    )
    with pytest.raises(ModelNotFound):
        [p async for p in unknown.pull_model("no-such-model")]
    cut = provider_for(
        lambda r: httpx.Response(
            200, content=ndjson({"status": "pulling abc", "total": 10, "completed": 1})
        )
    )
    with pytest.raises(ProviderResponseError, match="ended before completion"):
        [p async for p in cut.pull_model("bge-m3")]
    disk = provider_for(
        lambda r: httpx.Response(200, content=ndjson({"error": "no space left on device"}))
    )
    with pytest.raises(ProviderResponseError, match="no space left"):
        [p async for p in disk.pull_model("bge-m3")]


async def test_pull_can_be_cancelled_by_closing() -> None:
    provider = provider_for(
        lambda r: httpx.Response(
            200,
            content=ndjson(
                *({"status": "pulling", "total": 10, "completed": i} for i in range(10))
            ),
        )
    )
    stream = provider.pull_model("bge-m3")
    first = await anext(stream)
    await stream.aclose()  # type: ignore[attr-defined]
    assert first.completed == 0


def test_fake_vectors_are_normalized_and_similar_for_shared_words() -> None:
    def cosine(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    a = fake_vector("error 502 on the payment terminal", 64)
    b = fake_vector("payment terminal error", 64)
    c = fake_vector("vacation policy for employees", 64)
    assert abs(cosine(a, a) - 1) < 1e-9
    assert cosine(a, b) > cosine(a, c)


async def test_fake_provider_models_and_pull() -> None:
    fake = FakeEmbeddingProvider(installed=())
    assert not (await fake.get_model_info("m")).installed
    with pytest.raises(ModelNotFound):
        await fake.embed("x", "m")
    assert [p.status async for p in fake.pull_model("m")][-1] == "success"
    assert len(await fake.embed("x", "m")) == fake.dimension
