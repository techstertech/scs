"""Regression tests for receiver-member resolution across planned and persisted inheritance."""

from __future__ import annotations

from pathlib import Path

from scs.graph.models import RelationshipType
from scs.graph.native import NativeGraph
from scs.indexing.parser.native import NativeParser
from scs.indexing.pipeline import IngestionPipeline
from scs.providers.base import ProviderMetadata


def _native_graph(tmp_path: Path) -> NativeGraph:
    provider = ProviderMetadata("test", "disabled", 2, False, "offline")
    return NativeGraph(
        database_path=tmp_path / "graph.db",
        vector_path=tmp_path / "vectors.usearch",
        provider_metadata_path=tmp_path / "provider.json",
        provider=provider,
    )


def _node_id(graph: NativeGraph, repo_path: str, qualified_name: str) -> str:
    node_id = graph.resolve_node_id_by_qualified_name_sync(repo_path, qualified_name)
    assert node_id is not None, f"missing node for {qualified_name}"
    return node_id


def _outgoing_targets(
    graph: NativeGraph, source_id: str, relationship: RelationshipType
) -> set[str]:
    return {
        edge.target_id
        for edge in graph.get_edges_sync(source_id, direction="outgoing")
        if edge.relationship is relationship
    }


def test_fresh_ingestion_handles_typed_receiver_calling_unindexed_member(
    repository: Path, tmp_path: Path
) -> None:
    (repository / "handlers.ts").write_text(
        "export interface HandlerOptions {\n"
        "  readonly callback?: (() => void) | null | undefined;\n"
        "}\n"
        "\n"
        "export function invoke(options: HandlerOptions): void {\n"
        "  options.callback?.();\n"
        "}\n",
        encoding="utf-8",
    )
    graph = _native_graph(tmp_path)
    repo_path = str(repository.resolve())

    result = IngestionPipeline(graph=graph, parser=NativeParser()).ingest(repository)

    assert result.files_failed == 0
    _node_id(graph, repo_path, "handlers.HandlerOptions")
    _node_id(graph, repo_path, "handlers.invoke")


def test_fresh_ingestion_resolves_cross_file_inherited_receiver_calls_in_any_file_order(
    repository: Path, tmp_path: Path
) -> None:
    ts_dir = repository / "ts"
    ts_dir.mkdir()
    (ts_dir / "c_base.ts").write_text(
        "export class Base {\n"
        "  execute(): number {\n"
        "    return 1;\n"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    (ts_dir / "b_child.ts").write_text(
        'import { Base } from "./c_base";\n\nexport class Child extends Base {}\n',
        encoding="utf-8",
    )
    (ts_dir / "a_caller.ts").write_text(
        'import { Child } from "./b_child";\n'
        "\n"
        "export function run(c: Child): number {\n"
        "  return c.execute();\n"
        "}\n",
        encoding="utf-8",
    )

    py_dir = repository / "py"
    py_dir.mkdir()
    (py_dir / "c_base.py").write_text(
        "class Base:\n    def execute(self) -> int:\n        return 1\n",
        encoding="utf-8",
    )
    (py_dir / "b_child.py").write_text(
        "from py.c_base import Base\n\n\nclass Child(Base):\n    pass\n",
        encoding="utf-8",
    )
    (py_dir / "a_use.py").write_text(
        "from py.b_child import Child\n\n\ndef use(c: Child) -> int:\n    return c.execute()\n",
        encoding="utf-8",
    )

    graph = _native_graph(tmp_path)
    repo_path = str(repository.resolve())

    result = IngestionPipeline(graph=graph, parser=NativeParser()).ingest(repository)

    assert result.files_failed == 0

    ts_run_id = _node_id(graph, repo_path, "ts.a_caller.run")
    ts_base_exec_id = _node_id(graph, repo_path, "ts.c_base.Base.execute")
    assert ts_base_exec_id in _outgoing_targets(
        graph, ts_run_id, RelationshipType.CALLS
    )

    py_use_id = _node_id(graph, repo_path, "py.a_use.use")
    py_base_exec_id = _node_id(graph, repo_path, "py.c_base.Base.execute")
    assert py_base_exec_id in _outgoing_targets(
        graph, py_use_id, RelationshipType.CALLS
    )


def test_incremental_ingestion_uses_persisted_and_updated_inheritance_without_stale_edges(
    repository: Path, tmp_path: Path
) -> None:
    old_base = repository / "old_base.ts"
    new_base = repository / "new_base.ts"
    child = repository / "child.ts"
    caller = repository / "caller.ts"
    helper = repository / "helper.ts"

    old_base.write_text(
        "export class OldBase {\n  runOld(): number {\n    return 1;\n  }\n}\n",
        encoding="utf-8",
    )
    new_base.write_text(
        "export class NewBase {\n  runNew(): number {\n    return 2;\n  }\n}\n",
        encoding="utf-8",
    )
    child.write_text(
        'import { OldBase } from "./old_base";\n\nexport class Child extends OldBase {}\n',
        encoding="utf-8",
    )
    helper.write_text(
        "export function legacyHelper(): number {\n  return 3;\n}\n",
        encoding="utf-8",
    )
    caller.write_text(
        'import { Child } from "./child";\n'
        'import { legacyHelper } from "./helper";\n'
        "\n"
        "export function callChild(c: Child): number {\n"
        "  legacyHelper();\n"
        "  return c.runOld();\n"
        "}\n",
        encoding="utf-8",
    )

    graph = _native_graph(tmp_path)
    repo_path = str(repository.resolve())
    pipeline = IngestionPipeline(graph=graph, parser=NativeParser())

    initial = pipeline.ingest(repository)
    assert initial.files_failed == 0

    old_exec_id = _node_id(graph, repo_path, "old_base.OldBase.runOld")
    new_exec_id = _node_id(graph, repo_path, "new_base.NewBase.runNew")
    old_helper_id = _node_id(graph, repo_path, "helper.legacyHelper")

    # Sub-case A: unchanged child.ts (persisted inheritance), edited caller.ts.
    caller.write_text(
        'import { Child } from "./child";\n'
        'import { legacyHelper } from "./helper";\n'
        "\n"
        "export function callChild(c: Child): number {\n"
        "  legacyHelper();\n"
        "  return c.runOld();\n"
        "}\n"
        "\n"
        "export function callAgain(c: Child): number {\n"
        "  return c.runOld();\n"
        "}\n",
        encoding="utf-8",
    )
    sub_a = pipeline.ingest_files(repository, [caller])
    assert sub_a.files_failed == 0
    call_again_id = _node_id(graph, repo_path, "caller.callAgain")
    assert old_exec_id in _outgoing_targets(
        graph, call_again_id, RelationshipType.CALLS
    )

    # Sub-case B: child.ts switches base class from OldBase to NewBase alongside caller.ts.
    child.write_text(
        'import { NewBase } from "./new_base";\n\nexport class Child extends NewBase {}\n',
        encoding="utf-8",
    )
    caller.write_text(
        'import { Child } from "./child";\n'
        'import { legacyHelper } from "./helper";\n'
        "\n"
        "export function callChild(c: Child): number {\n"
        "  legacyHelper();\n"
        "  return c.runNew() + c.runOld();\n"
        "}\n",
        encoding="utf-8",
    )
    sub_b = pipeline.ingest_files(repository, [child, caller])
    assert sub_b.files_failed == 0
    call_child_id = _node_id(graph, repo_path, "caller.callChild")
    call_child_targets = _outgoing_targets(graph, call_child_id, RelationshipType.CALLS)
    assert new_exec_id in call_child_targets
    assert old_exec_id not in call_child_targets

    # Sub-case C: helper.ts removes legacyHelper while caller.ts still references it.
    helper.write_text(
        "export function freshHelper(): number {\n  return 4;\n}\n",
        encoding="utf-8",
    )
    caller.write_text(
        'import { Child } from "./child";\n'
        'import { legacyHelper } from "./helper";\n'
        "\n"
        "export function callStale(c: Child): number {\n"
        "  legacyHelper();\n"
        "  return c.runNew();\n"
        "}\n",
        encoding="utf-8",
    )
    sub_c = pipeline.ingest_files(repository, [helper, caller])
    assert sub_c.files_failed == 0
    assert graph.get_node_sync(old_helper_id) is None
    call_stale_id = _node_id(graph, repo_path, "caller.callStale")
    assert old_helper_id not in _outgoing_targets(
        graph, call_stale_id, RelationshipType.CALLS
    )
