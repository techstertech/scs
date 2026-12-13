"""Package globals require a manifest and a matching consumer registration."""

from pathlib import Path
from typing import cast

from scs.graph.native import NativeGraph
from scs.indexing.parser.native import NativeParser
from scs.indexing.pipeline import IngestionPipeline
from scs.providers.base import ProviderMetadata
from scs.services.impact import ChangedRange, changed_symbol_impact


def test_package_global_follows_test_scope_and_manifest_edits(
    repository: Path, tmp_path: Path
) -> None:
    provider = repository / "packages" / "counter"
    consumer = repository / "packages" / "view"
    for folder in (provider, consumer):
        folder.mkdir(parents=True)

    (provider / "package.js").write_text(
        "Package.onUse(function (api) { api.export('Counter'); api.addFiles('lib.js'); });"
    )
    (provider / "lib.js").write_text(
        "Counter = function () {};\n"
        "Counter.prototype.reset = function () {};\n"
        "Counter.start = function () {};"
    )
    manifest = consumer / "package.js"
    manifest.write_text(
        "Package.onUse(api => { api.addFiles('client.js'); });\n"
        "Package.onTest(api => { api.use(['counter@1.0.0']); api.addFiles('view_tests.js'); });"
    )
    for filename in ("client.js", "view_tests.js", "unregistered.js"):
        (consumer / filename).write_text(
            "Tinytest.add('counter', function () {\n"
            "  const value = new Counter();\n  value.reset();\n  Counter.start();\n});"
        )

    graph = NativeGraph(
        database_path=tmp_path / "graph.db", vector_path=tmp_path / "vectors.usearch",
        provider_metadata_path=tmp_path / "provider.json",
        provider=ProviderMetadata("test", "offline", 2, False, "offline"),
    )
    pipeline = IngestionPipeline(graph=graph, parser=NativeParser())
    assert pipeline.ingest(repository).files_failed == 0

    def impact(line: int = 0) -> dict[str, object]:
        span = ChangedRange(file_path="packages/counter/lib.js", start_line=line, end_line=line)
        return changed_symbol_impact(graph, str(repository.resolve()), [span], limit=20)

    result = impact()
    dependents = cast(list[dict[str, object]], result["dependents"])
    assert [node["name"] for node in dependents] == ["packages/view/view_tests.js"]
    assert len(cast(list[object], result["test_targets"])) == 1

    for line in (1, 2):
        assert impact(line)["total_test_targets"] == 1

    original = manifest.read_text()
    manifest.write_text("Package.onTest(api => { api.addFiles('view_tests.js'); });")
    assert pipeline.ingest_files(repository, [manifest]).files_failed == 0
    assert impact()["dependents"] == []

    manifest.write_text(original)
    assert pipeline.ingest_files(repository, [manifest]).files_failed == 0
    assert impact()["total_test_targets"] == 1

    manifest.unlink()
    pipeline.ingest_files(repository, [], ["packages/view/package.js"])
    assert impact()["dependents"] == []
