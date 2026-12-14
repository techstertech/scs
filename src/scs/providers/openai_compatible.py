"""Strict adapter for OpenAI and local OpenAI-compatible embedding APIs."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import Future
from contextlib import asynccontextmanager
from math import isfinite
from threading import Lock
from typing import Final, cast

import aiohttp

from scs.config import DEFAULT_LOCAL_EMBEDDING_DIMENSION, DEFAULT_LOCAL_EMBEDDING_MODEL
from scs.providers.base import ProviderMetadata, ProviderUnavailableError

QWEN_8B_MODELS: Final = frozenset({"Qwen3-Embedding-8B", DEFAULT_LOCAL_EMBEDDING_MODEL})
EMBEDDINGS_PATH: Final[str] = "embeddings"
DOCUMENT_PREFIX: Final[str] = "search_document"
QUERY_PREFIX: Final[str] = "search_query"
REQUEST_TIMEOUT_SECONDS: Final[float] = 30.0
# The configured model endpoint accepts at most 131,072 characters. Keep headroom for model
# instructions and future provider-side accounting changes.
MAX_EMBEDDING_REQUEST_CHARACTERS: Final[int] = 120_000
MAX_HTTP_ERROR_DETAIL_BYTES: Final[int] = 1_024
ProviderRequest = Callable[[dict[str, object]], Awaitable[object]]
ProviderRequestWithHeaders = Callable[
    [dict[str, object], dict[str, str]], Awaitable[object]
]


class OpenAICompatibleEmbeddingProvider:
    """Embed parser-owned text through a strictly validated local API boundary."""

    def __init__(
        self,
        *,
        base_url: str,
        model_name: str,
        dimension: int,
        batch_size: int = 32,
        provider_name: str = "openai-compatible",
        api_key: str | None = None,
        request: ProviderRequest | None = None,
        request_with_headers: ProviderRequestWithHeaders | None = None,
    ) -> None:
        self._base_url: str = base_url.rstrip("/")
        self._model_name: str = model_name
        self._dimension: int = dimension
        self._provider_name: str = provider_name
        self._api_key: str | None = api_key
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        self._batch_size: int = batch_size
        self._state: Lock = Lock()
        self._active_requests: int = 0
        self._idle: Future[None] | None = None
        self._request: ProviderRequest | None = request
        self._request_with_headers: ProviderRequestWithHeaders | None = (
            request_with_headers
        )
        self._unavailable_reason: str | None = (
            "OPENAI_API_KEY is not configured"
            if provider_name == "openai" and api_key is None
            else None
        )

    @property
    def metadata(self) -> ProviderMetadata:
        """Expose the durable identity that makes vectors interpretable."""

        return ProviderMetadata(
            provider=self._provider_name,
            model=self._model_name,
            dimension=self._dimension,
            available=self._unavailable_reason is None,
            reason=self._unavailable_reason,
        )

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed documents using the retrieval-document instruction prefix."""

        return await self._embed(DOCUMENT_PREFIX, texts)

    async def embed_query(self, text: str) -> list[float]:
        """Embed one query using the matching retrieval-query instruction prefix."""

        vectors = await self._embed(QUERY_PREFIX, [text])
        return vectors[0]

    async def _embed(self, prefix: str, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._provider_name == "openai" and self._api_key is None:
            raise ProviderUnavailableError("OPENAI_API_KEY is not configured")
        try:
            vectors: list[list[float]] = []
            inputs = [f"{prefix}: {text}" for text in texts]
            for batch in self._bounded_batches(inputs):
                payload: dict[str, object] = {
                    "model": self._model_name,
                    "input": batch,
                }
                # Compatible servers can reject optional parameters. Only request
                # a shorter vector for models with known dimension support.
                if (
                    self._provider_name == "openai-compatible"
                    and self._model_name.rsplit("/", 1)[-1] in QWEN_8B_MODELS
                    and self._dimension < DEFAULT_LOCAL_EMBEDDING_DIMENSION
                ):
                    payload["dimensions"] = self._dimension
                async with self._request_slot(interactive=prefix == QUERY_PREFIX):
                    response = await self._post(payload)
                vectors.extend(
                    self._parse_embeddings(response, expected_count=len(batch))
                )
            self._unavailable_reason = None
            return vectors
        except (
            aiohttp.ClientError,
            OSError,
            TimeoutError,
            TypeError,
            ValueError,
        ) as exc:
            self._unavailable_reason = str(exc)
            raise ProviderUnavailableError(
                f"OpenAI-compatible embedding provider is unavailable: {exc}"
            ) from exc

    @asynccontextmanager
    async def _request_slot(self, *, interactive: bool) -> AsyncGenerator[None]:
        """Admit queries immediately. Start each document request only when idle."""

        # Ingestion and search use different event loops. Hold the thread lock
        # only for bookkeeping. Each waiter wraps the shared signal on its loop.
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                while True:
                    with self._state:
                        idle = self._idle
                        if idle is None or interactive:
                            if idle is None:
                                self._idle = Future()
                            self._active_requests += 1
                            break

                    # Cancellation of one waiter must not cancel the signal.
                    await asyncio.shield(asyncio.wrap_future(idle))
        except TimeoutError as exc:
            # Local contention says nothing about the health of the endpoint.
            raise ProviderUnavailableError(
                "timed out waiting for document embedding capacity"
            ) from exc

        try:
            yield
        finally:
            with self._state:
                self._active_requests -= 1
                completed = self._idle if self._active_requests == 0 else None
                if completed is not None:
                    self._idle = None

            if completed is not None:
                completed.set_result(None)

    def _bounded_batches(self, inputs: Sequence[str]) -> list[list[str]]:
        """Group inputs without exceeding item or provider character limits."""

        batches: list[list[str]] = []
        batch: list[str] = []
        batch_characters = 0

        for input_text in inputs:
            input_characters = len(input_text)
            if input_characters > MAX_EMBEDDING_REQUEST_CHARACTERS:
                raise ValueError(
                    "embedding input is too large: "
                    f"{input_characters} characters exceeds the "
                    f"{MAX_EMBEDDING_REQUEST_CHARACTERS} character limit"
                )

            exceeds_item_limit = len(batch) == self._batch_size
            exceeds_character_limit = (
                batch_characters + input_characters > MAX_EMBEDDING_REQUEST_CHARACTERS
            )
            if batch and (exceeds_item_limit or exceeds_character_limit):
                batches.append(batch)
                batch = []
                batch_characters = 0

            batch.append(input_text)
            batch_characters += input_characters

        if batch:
            batches.append(batch)

        return batches

    async def _post(self, payload: dict[str, object]) -> object:
        headers = (
            {"Authorization": f"Bearer {self._api_key}"}
            if self._api_key is not None
            else {}
        )
        request_with_headers = self._request_with_headers
        if request_with_headers is not None:
            return await request_with_headers(payload, headers)
        request = self._request
        if request is not None:
            return await request(payload)
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{self._base_url}/{EMBEDDINGS_PATH}", json=payload, headers=headers
            ) as response:
                if response.status >= 400:
                    detail_bytes = await response.content.read(
                        MAX_HTTP_ERROR_DETAIL_BYTES + 1
                    )
                    detail = detail_bytes[:MAX_HTTP_ERROR_DETAIL_BYTES].decode(
                        errors="replace"
                    )
                    if len(detail_bytes) > MAX_HTTP_ERROR_DETAIL_BYTES:
                        detail = f"{detail}…"
                    reason = response.reason or f"HTTP {response.status}"
                    message = self._http_error_message(detail, reason)
                    raise aiohttp.ClientResponseError(
                        response.request_info,
                        response.history,
                        status=response.status,
                        message=message,
                        headers=response.headers,
                    )
                return cast(object, await response.json(content_type=None))

    @staticmethod
    def _http_error_message(detail: str, reason: str) -> str:
        """Prefer a bounded structured API detail over the generic HTTP reason."""

        stripped_detail = detail.strip()
        try:
            body = cast(object, json.loads(stripped_detail))
        except json.JSONDecodeError, TypeError:
            return stripped_detail or reason

        if isinstance(body, Mapping):
            structured_body = cast(Mapping[str, object], body)
            structured_detail = structured_body.get("detail")
            if isinstance(structured_detail, str) and structured_detail:
                return structured_detail
        return stripped_detail or reason

    def _parse_embeddings(
        self, response: object, *, expected_count: int
    ) -> list[list[float]]:
        if not isinstance(response, Mapping):
            raise ValueError("embedding response must be an object")
        response_object = cast(Mapping[str, object], response)
        raw_data = response_object.get("data")
        if not isinstance(raw_data, list):
            raise ValueError("embedding response count does not match request")
        data = cast(list[object], raw_data)
        if len(data) != expected_count:
            raise ValueError("embedding response count does not match request")
        ordered: list[list[float] | None] = [None] * expected_count
        for item in data:
            if not isinstance(item, Mapping):
                raise ValueError("embedding response data must contain objects")
            record = cast(Mapping[str, object], item)
            index = record.get("index")
            raw_embedding = record.get("embedding")
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not 0 <= index < expected_count
                or ordered[index] is not None
            ):
                raise ValueError(
                    "embedding response indexes must be unique and contiguous"
                )
            if not isinstance(raw_embedding, list):
                raise ValueError(
                    "embedding response entry must contain an embedding list"
                )
            vector = [
                self._component(value) for value in cast(list[object], raw_embedding)
            ]
            if len(vector) != self._dimension:
                raise ValueError(
                    "embedding dimension mismatch: "
                    f"expected {self._dimension}, got {len(vector)}"
                )
            ordered[index] = vector
        if any(vector is None for vector in ordered):
            raise ValueError("embedding response indexes must be contiguous")
        return [cast(list[float], vector) for vector in ordered]

    @staticmethod
    def _component(value: object) -> float:
        """Reject non-numeric JSON values before they reach the vector store."""

        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("embedding components must be numeric")
        try:
            component = float(value)
        except OverflowError as exc:
            raise ValueError("embedding components must be finite") from exc
        if not isfinite(component):
            raise ValueError("embedding components must be finite")
        return component
