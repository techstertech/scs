"""Measure embedding throughput and query latency with generated text only."""

from __future__ import annotations

import argparse
import asyncio
from itertools import product
import json
from time import perf_counter

from scs.config import SCSSettings
from scs.providers.base import ProviderUnavailableError
from scs.providers.openai_compatible import OpenAICompatibleEmbeddingProvider

BATCH_SIZES = (32, 64, 128)
CONCURRENCIES = (1, 2)
DOCUMENT_COUNT = max(BATCH_SIZES) * max(CONCURRENCIES)


async def trial(
    settings: SCSSettings,
    number: int,
    size: int,
    concurrency: int,
    grouped: bool,
) -> dict[str, object]:
    # Rotate lengths so mixed batches include the full range. Equal-width
    # identifiers distinguish trials without changing the request lengths.
    texts = [
        f"synthetic {number:02d}-{index:03d} "
        + "example " * (8, 20, 50, 100)[index % 4]
        for index in range(DOCUMENT_COUNT)
    ]
    if grouped:
        texts.sort(key=len)

    def provider() -> OpenAICompatibleEmbeddingProvider:
        return OpenAICompatibleEmbeddingProvider(
            base_url=settings.openai_compatible_base_url,
            model_name=settings.embedding_model,
            dimension=settings.embedding_dimension,
            batch_size=size,
        )

    batches = (texts[offset : offset + size] for offset in range(0, len(texts), size))
    completed = 0
    errors = 0

    async def worker() -> None:
        nonlocal completed, errors
        client = provider()
        for batch in batches:
            try:
                _ = await client.embed_documents(batch)
            except ProviderUnavailableError, TimeoutError:
                errors += 1
            else:
                completed += len(batch)

    async def interactive() -> float | None:
        started = perf_counter()
        try:
            _ = await provider().embed_query(
                f"synthetic interactive query {number:02d}"
            )
        except ProviderUnavailableError, TimeoutError:
            return None
        return round((perf_counter() - started) * 1000, 3)

    # Start the query after scheduling the document workers. Its tail latency
    # must not extend the measured document interval.
    start = perf_counter()
    async with asyncio.TaskGroup() as group:
        workers = [group.create_task(worker()) for _ in range(concurrency)]
        query = group.create_task(interactive())
        for task in workers:
            await task
        elapsed = perf_counter() - start

    return {
        "batch_size": size,
        "concurrency": concurrency,
        "grouped": grouped,
        "documents": completed,
        "seconds": round(elapsed, 4),
        "documents_per_second": round(completed / elapsed, 2),
        "batch_errors": errors,
        "query_ms": query.result(),
    }


async def benchmark(settings: SCSSettings) -> int:
    failed = False
    cases = product(BATCH_SIZES, CONCURRENCIES, (False, True))
    for number, (size, concurrency, grouped) in enumerate(cases):
        row = await trial(settings, number, size, concurrency, grouped)
        print(json.dumps(row), flush=True)
        failed |= bool(row["batch_errors"]) or row["query_ms"] is None
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--run", required=True, action="store_true", help="Send synthetic HTTP requests"
    )
    _ = parser.parse_args()
    settings = SCSSettings()
    if settings.embedding_provider != "openai_compatible":
        parser.error("requires the configured openai_compatible embedding provider")
    return asyncio.run(benchmark(settings))


if __name__ == "__main__":
    raise SystemExit(main())
