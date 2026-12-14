"""Bounded document reuse for the daemon's serial ingestion worker."""

from __future__ import annotations

import hashlib
from array import array
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from scs.providers.base import EmbeddingProvider, ProviderMetadata, ProviderUnavailableError

# Cap both the packed float32 payload and the number of Python objects.
MAX_VECTOR_BYTES: Final = 64 * 1024 * 1024
MAX_ENTRIES: Final = 16_384

type _Key = tuple[str, str, str, str, int, bytes]


class DocumentCache:
    """Share a single memory budget across jobs without sharing project data."""

    def __init__(self, max_entries: int = MAX_ENTRIES) -> None:
        self._entries: OrderedDict[_Key, array[float]] = OrderedDict()
        self._capacity: int = max(0, max_entries)
        self._bytes: int = 0

    def bind(self, provider: EmbeddingProvider, store: str, generation: str) -> EmbeddingProvider:
        return _JobEmbeddings(self, provider, store, generation)

    def discard(self, store: str) -> None:
        for key in [key for key in self._entries if key[0] == store]:
            self._remove(key)

    def _remove(self, key: _Key) -> None:
        vector = self._entries.pop(key)
        self._bytes -= len(vector) * vector.itemsize

    def lookup(self, key: _Key) -> list[float] | None:
        packed = self._entries.get(key)
        if packed is None:
            return None
        self._entries.move_to_end(key)
        return packed.tolist()

    def remember(self, key: _Key, vector: list[float]) -> None:
        packed = array("f", vector)
        if key in self._entries:
            self._remove(key)
        self._entries[key] = packed
        self._bytes += len(packed) * packed.itemsize
        while self._bytes > MAX_VECTOR_BYTES or len(self._entries) > self._capacity:
            self._remove(next(iter(self._entries)))


@dataclass(frozen=True, slots=True)
class _JobEmbeddings:
    cache: DocumentCache
    provider: EmbeddingProvider
    store: str
    generation: str

    @property
    def metadata(self) -> ProviderMetadata:
        return self.provider.metadata

    async def embed_query(self, text: str) -> list[float]:
        return await self.provider.embed_query(text)

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        identity = self.metadata
        prefix = (self.store, self.generation, identity.provider, identity.model, identity.dimension)
        keys = {
            text: (*prefix, hashlib.sha256(text.encode()).digest())
            for text in dict.fromkeys(texts)
        }
        # Keep this batch independent of eviction while inserting its misses.
        resolved: dict[str, list[float]] = {}
        missing: list[str] = []
        for text, key in keys.items():
            vector = self.cache.lookup(key)
            if vector is None:
                missing.append(text)
            else:
                resolved[text] = vector

        if missing:
            # Similar lengths reduce padding in provider microbatches. The
            # final lookup restores node order, including duplicate inputs.
            missing.sort(key=len)
            vectors = await self.provider.embed_documents(missing)
            if len(vectors) != len(missing) or any(len(v) != identity.dimension for v in vectors):
                raise ProviderUnavailableError("Embedding response shape does not match inputs")
            for text, vector in zip(missing, vectors, strict=True):
                self.cache.remember(keys[text], vector)
                resolved[text] = vector

        return [resolved[text] for text in texts]
