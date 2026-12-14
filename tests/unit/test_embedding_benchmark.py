"""Run the benchmark entry point with a transport that cannot send HTTP requests."""

import asyncio
import json
from pathlib import Path
import runpy
import sys
from typing import cast

import pytest

from scs.providers.openai_compatible import OpenAICompatibleEmbeddingProvider

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/benchmark-embeddings.py"


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config.toml").write_text('model_profile = "external"\n')
    monkeypatch.setenv("SCS_HOME", str(tmp_path))


def invoke(monkeypatch: pytest.MonkeyPatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *args])
    with pytest.raises(SystemExit) as exit_info:
        _ = runpy.run_path(str(SCRIPT), run_name="__main__")
    return cast(int, exit_info.value.code)


def test_benchmark_requires_opt_in_and_configured_compatible_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def forbidden(*args: object) -> object:
        pytest.fail("unexpected network request")

    monkeypatch.setattr(OpenAICompatibleEmbeddingProvider, "_post", forbidden)
    monkeypatch.setenv("SCS_EMBEDDING_PROVIDER", "openai")
    assert invoke(monkeypatch) == 2
    assert invoke(monkeypatch, "--run") == 2


def test_synthetic_matrix_measures_overlap_and_reports_failures(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    active = 0
    overlaps: list[int] = []
    batches: list[list[int]] = []

    async def post(_provider: object, payload: dict[str, object]) -> object:
        nonlocal active
        inputs = cast(list[str], payload["input"])
        assert all(
            text.startswith(("search_document: synthetic", "search_query: synthetic"))
            for text in inputs
        )
        if inputs[0].startswith("search_query:"):
            overlaps.append(active)
            if len(overlaps) == 1:
                raise TimeoutError("private query detail")
        else:
            active += 1
            batches.append([len(text) for text in inputs])
            try:
                await asyncio.sleep(0)
                if len(batches) == 1:
                    raise OSError("private batch detail")
            finally:
                active -= 1
        return {
            "data": [
                {"index": index, "embedding": [1.0, 0.0]}
                for index in range(len(inputs))
            ]
        }

    monkeypatch.setattr(OpenAICompatibleEmbeddingProvider, "_post", post)
    monkeypatch.setenv("SCS_EMBEDDING_PROVIDER", "openai_compatible")
    monkeypatch.setenv("SCS_EMBEDDING_DIMENSION", "2")
    assert invoke(monkeypatch, "--run") == 1
    output = capsys.readouterr().out
    assert "private" not in output
    rows = [cast(dict[str, object], json.loads(line)) for line in output.splitlines()]
    assert len(rows) == 12
    assert {(r["batch_size"], r["concurrency"], r["grouped"]) for r in rows} == {
        (size, workers, group)
        for size in (32, 64, 128)
        for workers in (1, 2)
        for group in (False, True)
    }
    assert overlaps == [row["concurrency"] for row in rows]
    assert rows[0]["query_ms"] is None and rows[0]["batch_errors"] == 1
    assert rows[0]["documents"] == 224
    assert all(
        row["query_ms"] is not None and row["documents"] == 256 for row in rows[1:]
    )
    for row in rows:
        size = cast(int, row["batch_size"])
        count = 256 // size
        lengths = [length for batch in batches[:count] for length in batch]
        assert (lengths == sorted(lengths)) is row["grouped"]
        assert cast(float, row["documents_per_second"]) > 0
        del batches[:count]
    assert not batches
