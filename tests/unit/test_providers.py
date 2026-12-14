from __future__ import annotations

import asyncio
import json
from concurrent.futures import Future
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest

from scs.providers.base import EmbeddingProvider, ProviderUnavailableError
from scs.providers.mlx import MLXEmbeddingProvider
from scs.providers.openai_compatible_reranking import (
    OpenAICompatibleRerankingProvider,
)
from scs.providers.openai_compatible import OpenAICompatibleEmbeddingProvider
from scs.providers.openai_compatible import (
    MAX_EMBEDDING_REQUEST_CHARACTERS,
    MAX_HTTP_ERROR_DETAIL_BYTES,
)


class FakeModel:
    def encode(self, texts: list[str]) -> list[list[float]]:
        return [[float(index), 1.0] for index, _ in enumerate(texts)]


class DecimalModel:
    def encode(self, texts: list[str]) -> list[list[Decimal]]:
        return [[Decimal("1.25"), Decimal("2.5")] for _ in texts]


def test_provider_metadata_is_persistable() -> None:
    provider = MLXEmbeddingProvider(
        model_name="nomic-ai/nomic-embed-text-v1.5",
        dimension=2,
        loader=lambda _: FakeModel(),
    )

    assert isinstance(provider, EmbeddingProvider)
    assert json.loads(json.dumps(provider.metadata.to_dict())) == {
        "available": True,
        "dimension": 2,
        "model": "nomic-ai/nomic-embed-text-v1.5",
        "provider": "mlx",
        "reason": None,
    }


@pytest.mark.asyncio
async def test_embedding_adapter_preserves_order_and_dimension() -> None:
    provider = MLXEmbeddingProvider(
        dimension=2, batch_size=1, loader=lambda _: FakeModel()
    )

    assert await provider.embed_documents(["one", "two"]) == [
        [0.0, 1.0],
        [0.0, 1.0],
    ]
    assert await provider.embed_query("query") == [0.0, 1.0]


@pytest.mark.asyncio
async def test_embedding_adapter_preserves_float_convertible_scalars() -> None:
    """Custom numeric scalars remain valid at the optional provider boundary."""

    provider = MLXEmbeddingProvider(dimension=2, loader=lambda _: DecimalModel())

    assert await provider.embed_query("query") == [1.25, 2.5]


@pytest.mark.asyncio
async def test_missing_optional_provider_degrades() -> None:
    provider = MLXEmbeddingProvider(
        loader=lambda _: (_ for _ in ()).throw(ImportError("missing"))
    )

    with pytest.raises(ProviderUnavailableError, match="unavailable"):
        await provider.embed_query("query")

    assert provider.metadata.available is False
    assert provider.metadata.reason == "missing"


@pytest.mark.asyncio
async def test_openai_compatible_provider_preserves_response_index_order() -> None:
    payloads: list[dict[str, object]] = []

    async def request(payload: dict[str, object]) -> object:
        payloads.append(payload)
        return {
            "data": [
                {"index": 1, "embedding": [0.0, 1.0]},
                {"index": 0, "embedding": [1.0, 0.0]},
            ]
        }

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
        request=request,
    )

    assert await provider.embed_documents(["first", "second"]) == [
        [1.0, 0.0],
        [0.0, 1.0],
    ]
    assert payloads == [
        {
            "model": "test-embedding",
            "input": ["search_document: first", "search_document: second"],
        }
    ]


@pytest.mark.asyncio
async def test_openai_compatible_provider_batches_by_items_and_characters() -> None:
    requested_batches: list[list[str]] = []

    async def request(payload: dict[str, object]) -> object:
        raw_inputs = payload["input"]
        assert isinstance(raw_inputs, list)
        inputs = cast(list[object], raw_inputs)
        assert all(isinstance(item, str) for item in inputs)
        typed_inputs = cast(list[str], inputs)
        requested_batches.append(typed_inputs)
        batch_number = len(requested_batches) - 1
        return {
            "data": [
                {"index": index, "embedding": [float(batch_number), 1.0]}
                for index, _ in enumerate(typed_inputs)
            ]
        }

    prefix_length = len("search_document: ")
    text_length = MAX_EMBEDDING_REQUEST_CHARACTERS // 2 - prefix_length + 1
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
        batch_size=2,
        request=request,
    )

    assert await provider.embed_documents(["a" * text_length] * 3) == [
        [0.0, 1.0],
        [1.0, 1.0],
        [2.0, 1.0],
    ]
    assert [len(batch) for batch in requested_batches] == [1, 1, 1]
    assert all(
        sum(len(item) for item in batch) <= MAX_EMBEDDING_REQUEST_CHARACTERS
        for batch in requested_batches
    )


@pytest.mark.asyncio
async def test_query_in_another_loop_holds_the_next_document_request() -> None:
    loop = asyncio.get_running_loop()
    first_finished = asyncio.Event()
    query_started = asyncio.Event()
    release_query: Future[None] = Future()
    calls: list[str] = []

    async def request(payload: dict[str, object]) -> object:
        (text,) = cast(list[str], payload["input"])
        calls.append(text)
        if text == "search_document: first":
            await query_started.wait()
            first_finished.set()
        elif text == "search_query: interactive":
            loop.call_soon_threadsafe(query_started.set)
            async with asyncio.timeout(5):
                await asyncio.shield(asyncio.wrap_future(release_query))
        return {"data": [{"index": 0, "embedding": [1.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=1,
        batch_size=1,
        request=request,
    )

    def query_from_thread() -> list[float]:
        return asyncio.run(provider.embed_query("interactive"))

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        documents = tasks.create_task(
            provider.embed_documents(["first", "second"]), eager_start=True
        )
        query = tasks.create_task(asyncio.to_thread(query_from_thread))
        try:
            await first_finished.wait()
            assert calls == ["search_document: first", "search_query: interactive"]
        finally:
            release_query.set_result(None)

    assert calls[-1] == "search_document: second"
    assert documents.result() == [[1.0], [1.0]]
    assert query.result() == [1.0]


@pytest.mark.asyncio
async def test_document_wait_timeout_and_query_cancellation_release_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def request(payload: dict[str, object]) -> object:
        (text,) = cast(list[str], payload["input"])
        calls.append(text)
        if text == "search_query: active":
            await asyncio.Event().wait()
        return {"data": [{"index": 0, "embedding": [1.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=1,
        request=request,
    )

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        query = tasks.create_task(provider.embed_query("active"), eager_start=True)
        try:
            with monkeypatch.context() as patch:
                patch.setattr("scs.providers.openai_compatible.REQUEST_TIMEOUT_SECONDS", 0)
                with pytest.raises(ProviderUnavailableError, match="capacity"):
                    await provider.embed_documents(["expired"])
            assert provider.metadata.available
            queued = tasks.create_task(provider.embed_documents(["queued"]), eager_start=True)
            assert calls == ["search_query: active"]
        finally:
            query.cancel()

    assert queued.result() == [[1.0]]
    assert calls == ["search_query: active", "search_document: queued"]


@pytest.mark.asyncio
async def test_failed_document_releases_the_next_request() -> None:
    release = asyncio.Event()
    calls: list[str] = []

    async def request(payload: dict[str, object]) -> object:
        (text,) = cast(list[str], payload["input"])
        calls.append(text)
        if text == "search_document: failing":
            await release.wait()
            raise OSError("offline")
        return {"data": [{"index": 0, "embedding": [1.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=1,
        request=request,
    )

    async def failed_document() -> None:
        with pytest.raises(ProviderUnavailableError, match="offline"):
            await provider.embed_documents(["failing"])

    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(failed_document(), eager_start=True)
        queued = tasks.create_task(provider.embed_documents(["next"]), eager_start=True)
        assert calls == ["search_document: failing"]
        release.set()

    assert queued.result() == [[1.0]]
    assert provider.metadata.available


@pytest.mark.asyncio
async def test_openai_compatible_provider_rejects_single_oversized_input() -> None:
    requested = False

    async def request(_payload: dict[str, object]) -> object:
        nonlocal requested
        requested = True
        return {"data": []}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
        request=request,
    )

    oversized = "a" * MAX_EMBEDDING_REQUEST_CHARACTERS
    with pytest.raises(ProviderUnavailableError, match="embedding input is too large"):
        await provider.embed_query(oversized)

    assert requested is False


@pytest.mark.asyncio
async def test_openai_compatible_provider_surfaces_bounded_http_error_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server_detail = "embedding input is too large"
    trailing_body = "x" * MAX_HTTP_ERROR_DETAIL_BYTES
    response_body = (
        json.dumps({"detail": server_detail}).encode() + trailing_body.encode()
    )
    read_sizes: list[int] = []

    class FakeContent:
        async def read(self, size: int) -> bytes:
            read_sizes.append(size)
            return response_body[:size]

    class FakeResponse:
        status: int = 422
        reason: str = "Unprocessable Entity"
        request_info: SimpleNamespace = SimpleNamespace(
            real_url="http://127.0.0.1:10000/v1/embeddings"
        )
        history: tuple[object, ...] = ()
        headers: dict[str, str] = {}
        content: FakeContent = FakeContent()

        async def __aenter__(self) -> FakeResponse:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    class FakeSession:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> FakeSession:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        def post(self, *_args: object, **_kwargs: object) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr(
        "scs.providers.openai_compatible.aiohttp.ClientSession", FakeSession
    )
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
    )

    with pytest.raises(ProviderUnavailableError) as error:
        await provider.embed_query("query")

    message = str(error.value)
    assert server_detail in message
    assert trailing_body not in message
    assert read_sizes == [MAX_HTTP_ERROR_DETAIL_BYTES + 1]


@pytest.mark.asyncio
async def test_openai_provider_sends_bearer_authentication() -> None:
    requests: list[tuple[dict[str, object], dict[str, str]]] = []

    async def request(payload: dict[str, object], headers: dict[str, str]) -> object:
        requests.append((payload, headers))
        return {"data": [{"index": 0, "embedding": [1.0, 0.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="https://api.openai.com/v1",
        model_name="text-embedding-3-small",
        dimension=2,
        provider_name="openai",
        api_key="secret-key",
        request_with_headers=request,
    )

    await provider.embed_query("query")

    assert provider.metadata.provider == "openai"
    assert requests[0][1] == {"Authorization": "Bearer secret-key"}


@pytest.mark.asyncio
async def test_openai_provider_without_api_key_is_unavailable() -> None:
    provider = OpenAICompatibleEmbeddingProvider(
        base_url="https://api.openai.com/v1",
        model_name="text-embedding-3-small",
        dimension=2,
        provider_name="openai",
    )

    assert provider.metadata.available is False
    assert provider.metadata.reason == "OPENAI_API_KEY is not configured"
    with pytest.raises(ProviderUnavailableError, match="not configured"):
        await provider.embed_query("query")


@pytest.mark.asyncio
async def test_openai_compatible_provider_sends_no_authentication() -> None:
    headers_seen: list[dict[str, str]] = []

    async def request(_payload: dict[str, object], headers: dict[str, str]) -> object:
        headers_seen.append(headers)
        return {"data": [{"index": 0, "embedding": [1.0, 0.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="local-model",
        dimension=2,
        provider_name="openai-compatible",
        api_key=None,
        request_with_headers=request,
    )

    await provider.embed_query("query")

    assert headers_seen == [{}]


@pytest.mark.asyncio
async def test_openai_compatible_provider_rejects_malformed_vectors() -> None:
    async def malformed(_payload: dict[str, object]) -> object:
        return {"data": [{"index": 0, "embedding": [1.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
        request=malformed,
    )

    with pytest.raises(ProviderUnavailableError, match="dimension mismatch"):
        await provider.embed_query("query")

    assert provider.metadata.available is False


@pytest.mark.asyncio
@pytest.mark.parametrize("component", [float("nan"), float("inf"), float("-inf")])
async def test_openai_compatible_provider_rejects_nonfinite_components(
    component: float,
) -> None:
    async def nonfinite(_payload: dict[str, object]) -> object:
        return {"data": [{"index": 0, "embedding": [component, 0.0]}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
        request=nonfinite,
    )

    with pytest.raises(ProviderUnavailableError, match="finite"):
        await provider.embed_query("query")


@pytest.mark.asyncio
async def test_openai_compatible_provider_recovers_and_honors_batch_size() -> None:
    attempts = 0
    payloads: list[dict[str, object]] = []

    async def transient_then_healthy(payload: dict[str, object]) -> object:
        nonlocal attempts
        attempts += 1
        payloads.append(payload)
        if attempts == 1:
            raise OSError("local provider is starting")
        raw_inputs = payload["input"]
        assert isinstance(raw_inputs, list)
        inputs = cast(list[object], raw_inputs)
        return {
            "data": [
                {"index": index, "embedding": [float(index), 1.0]}
                for index, _ in enumerate(inputs)
            ]
        }

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-embedding",
        dimension=2,
        batch_size=1,
        request=transient_then_healthy,
    )

    with pytest.raises(ProviderUnavailableError, match="starting"):
        await provider.embed_query("first")
    assert provider.metadata.available is False
    assert await provider.embed_documents(["one", "two"]) == [[0.0, 1.0], [0.0, 1.0]]
    assert provider.metadata.available is True
    assert [payload["input"] for payload in payloads] == [
        ["search_query: first"],
        ["search_document: one"],
        ["search_document: two"],
    ]


@pytest.mark.asyncio
async def test_openai_compatible_reranker_preserves_ranked_indexes_and_exact_request() -> (
    None
):
    payloads: list[dict[str, object]] = []

    async def request(payload: dict[str, object]) -> object:
        payloads.append(payload)
        return {
            "results": [
                {"index": 2, "relevance_score": 0.9},
                {"index": 0, "relevance_score": 0.4},
            ]
        }

    provider = OpenAICompatibleRerankingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-reranker",
        request=request,
    )

    results = await provider.rerank(
        "find parser",
        ["storage", "transport", "parser"],
        limit=2,
    )

    assert [(result.index, result.score) for result in results] == [
        (2, 0.9),
        (0, 0.4),
    ]
    assert payloads == [
        {
            "model": "test-reranker",
            "query": "find parser",
            "documents": ["storage", "transport", "parser"],
            "top_n": 2,
            "return_documents": False,
        }
    ]
    assert provider.metadata.available is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        {"results": [{"index": 0, "relevance_score": 0.5}]},
        {
            "results": [
                {"index": 0, "relevance_score": 0.5},
                {"index": 0, "relevance_score": 0.4},
            ]
        },
        {
            "results": [
                {"index": 0, "relevance_score": 0.5},
                {"index": 9, "relevance_score": 0.4},
            ]
        },
        {
            "results": [
                {"index": 0, "relevance_score": 0.5},
                {"index": 1, "relevance_score": float("nan")},
            ]
        },
    ],
)
async def test_openai_compatible_reranker_rejects_incomplete_or_invalid_results(
    response: object,
) -> None:
    async def request(_payload: dict[str, object]) -> object:
        return response

    provider = OpenAICompatibleRerankingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-reranker",
        request=request,
    )

    with pytest.raises(ProviderUnavailableError):
        await provider.rerank("query", ["first", "second"], limit=2)

    assert provider.metadata.available is False


@pytest.mark.asyncio
async def test_openai_compatible_reranker_recovers_after_transient_failure() -> None:
    attempts = 0

    async def request(_payload: dict[str, object]) -> object:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("local provider is starting")
        return {"results": [{"index": 0, "relevance_score": 0.75}]}

    provider = OpenAICompatibleRerankingProvider(
        base_url="http://127.0.0.1:10000/v1",
        model_name="test-reranker",
        request=request,
    )

    with pytest.raises(ProviderUnavailableError, match="starting"):
        await provider.rerank("query", ["document"], limit=1)
    assert provider.metadata.available is False

    assert (await provider.rerank("query", ["document"], limit=1))[0].score == 0.75
    assert provider.metadata.available is True


@pytest.mark.parametrize("trusted_hosts", [(), ("another-host",), ("*.tailnet.ts.net",)])
def test_reranker_rejects_remote_hosts_without_exact_trust(trusted_hosts: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="exact trusted host"):
        OpenAICompatibleRerankingProvider(
            base_url="http://model-host.tailnet.ts.net:10000/v1",
            model_name="reranker",
            trusted_hosts=trusted_hosts,
        )


def test_reranker_accepts_case_insensitive_exact_trust() -> None:
    provider = OpenAICompatibleRerankingProvider(
        base_url="http://model-host.tailnet.ts.net:10000/v1",
        model_name="reranker",
        trusted_hosts=("MODEL-HOST.TAILNET.TS.NET",),
    )

    assert provider.endpoint == "http://model-host.tailnet.ts.net:10000/v1/rerank"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "model, dimension, expected",
    [
        ("mlx-community/Qwen3-Embedding-8B-4bit-DWQ", 1024, 1024),
        ("Qwen/Qwen3-Embedding-8B", 512, 512),
        ("Qwen3-Embedding-8B-4bit-DWQ", 4096, None),
        ("other-embedding", 1024, None),
    ],
)
async def test_reduced_embedding_dimensions_apply_to_documents_and_queries(
    model: str, dimension: int, expected: int | None,
) -> None:
    requests: list[dict[str, object]] = []

    async def request(payload: dict[str, object]) -> object:
        requests.append(payload)
        return {"data": [{"index": 0, "embedding": [1.0] * dimension}]}

    provider = OpenAICompatibleEmbeddingProvider(
        base_url="http://localhost", model_name=model, dimension=dimension,
        batch_size=1, request=request,
    )
    await provider.embed_documents(["first", "second"])
    await provider.embed_query("query")

    assert len(requests) == 3
    for payload in requests:
        if expected is None:
            assert "dimensions" not in payload
        else:
            assert payload["dimensions"] == expected
