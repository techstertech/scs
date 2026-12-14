"""Model work follows distinct document inputs independently of node identity."""

from collections.abc import Sequence
from pathlib import Path
from typing import override

import pytest

from conftest import FakeEmbeddings, FakeGraph, FakeParser
from scs.indexing.document_cache import DocumentCache
from scs.indexing.pipeline import IngestionPipeline
from scs.providers.base import ProviderMetadata, ProviderUnavailableError


def test_edit_reuses_unchanged_text_across_jobs(repository: Path) -> None:
    model = FakeEmbeddings()
    graph = FakeGraph()
    cache = DocumentCache()
    source = repository / "example.py"

    for name in ("first", "second"):
        source.write_text(f"def keep(): pass\ndef {name}(): pass\n")
        result = IngestionPipeline(
            graph=graph, parser=FakeParser(),
            embeddings=cache.bind(model, "project", "generation"),
        ).ingest(repository)
        assert result.files_failed == 0
        assert result.embeddings_created == 3

    assert model.document_inputs == [
        "file: example", "function example.keep ", "function example.first ",
        "function example.second ",
    ]
    assert graph.embeddings.keys() == graph.nodes.keys()


@pytest.mark.asyncio
async def test_grouped_misses_restore_input_order_and_queries_bypass_cache() -> None:
    model = FakeEmbeddings()
    bound = DocumentCache().bind(model, "project", "generation")
    texts = ["longer", "one", "longer"]
    expected = [[float(len(text)), 1.0] for text in texts]

    assert await bound.embed_documents(texts) == expected
    assert await bound.embed_documents(list(reversed(texts))) == expected[::-1]
    assert model.document_inputs == ["one", "longer"]
    assert await bound.embed_query("one") == [3.0, 1.0]


@pytest.mark.asyncio
async def test_project_generation_model_and_invalidation_bound_reuse() -> None:
    class OtherModel(FakeEmbeddings):
        @property
        @override
        def metadata(self) -> ProviderMetadata:
            return ProviderMetadata("fake", "different", 2)

    model = FakeEmbeddings()
    other = OtherModel()
    cache = DocumentCache()
    for project, generation in (("a", "1"), ("b", "1"), ("a", "2")):
        await cache.bind(model, project, generation).embed_documents(["same"])
    await cache.bind(other, "a", "2").embed_documents(["same"])
    cache.discard("a")
    for project in ("a", "b"):
        await cache.bind(model, project, "1").embed_documents(["same"])

    assert model.document_inputs == ["same"] * 4
    assert other.document_inputs == ["same"]


@pytest.mark.asyncio
async def test_eviction_and_partial_response_do_not_drop_documents() -> None:
    class ShortResponse(FakeEmbeddings):
        @override
        async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            return (await super().embed_documents(texts))[:-1]

    cache = DocumentCache(max_entries=1)
    with pytest.raises(ProviderUnavailableError):
        await cache.bind(ShortResponse(), "p", "g").embed_documents(["a", "bb"])

    model = FakeEmbeddings()
    bound = cache.bind(model, "p", "g")
    assert await bound.embed_documents(["a", "bb", "a"]) == [[1.0, 1.0], [2.0, 1.0], [1.0, 1.0]]
    await bound.embed_documents(["a"])
    assert model.document_inputs == ["a", "bb", "a"]
