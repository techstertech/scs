"""Typed Python adapter over the packaged ``scs._scs_native`` module."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Callable
from typing import NotRequired, Protocol, TypedDict, Unpack, cast

from scs.graph.models import Edge, Node, NodeType, SearchResult
from scs.graph.gating import GraphMutationGate, graph_mutation, graph_read
from scs.providers.base import ProviderMetadata

PROVIDER_METADATA_SCHEMA_VERSION = 1
VECTOR_QUARANTINE_SUFFIX = ".quarantine"


class NativeModuleUnavailableError(RuntimeError):
    """Raised when the standalone SCS native extension is not installed."""


class _NativeGraphHandle(Protocol):
    """Native methods required by the authoritative Python pipeline."""

    def get_or_create_repo(self, path: str) -> int: ...
    def resolve_repo_id(self, path: str) -> int | None: ...
    def resolve_node_id_by_qualified_name(
        self, repo_path: str, qualified_name: str
    ) -> str | None: ...
    def resolve_repo_path(self, repo_id: int) -> str | None: ...
    def get_file_node_map(self, repo_id: int) -> object: ...
    def batch_upsert_nodes(self, nodes_json: str) -> int: ...
    def batch_upsert_edges(self, edges_json: str) -> int: ...
    def delete_edge(self, edge_id: str) -> bool: ...
    def batch_upsert_embeddings(self, embeddings_json: str) -> int: ...
    def flush_vector_index(self) -> bool: ...
    def reopened_vectors_contain(self, node_ids: list[str]) -> bool: ...
    def reopened_vectors_absent(self, node_ids: list[str]) -> bool: ...
    def get_all_ingested_files(self, repo_path: str) -> str: ...
    def get_all_ingested_file_languages(self, repo_path: str) -> str: ...
    def get_file_paths_for_repo(self, repo_path: str) -> list[str]: ...
    def get_node_ids_for_file(self, repo_path: str, rel_path: str) -> list[str]: ...
    def delete_node(self, node_id: str) -> bool: ...
    def delete_nodes(self, node_ids: list[str]) -> int: ...
    def delete_ingested_file(self, repo_path: str, rel_path: str) -> None: ...
    def delete_ingestion_record(self, repo_path: str, rel_path: str) -> None: ...
    def delete_ingestion_records_batch(
        self, repo_path: str, rel_paths: list[str]
    ) -> int: ...
    def remove_file_graph_and_vector(self, repo_path: str, rel_path: str) -> int: ...
    def upsert_ingested_file(self, **kwargs: object) -> None: ...
    def acknowledge_ingested_files_batch(self, records_json: str) -> int: ...
    def search_by_name(
        self, query: str, node_type: str | None, limit: int, repo_id: int | None
    ) -> object: ...
    def search_by_vector(
        self,
        embedding: list[float],
        node_type: str | None,
        limit: int,
        repo_id: int | None,
    ) -> object: ...
    def get_node(self, node_id: str) -> object | None: ...
    def batch_get_nodes(self, node_ids: list[str]) -> object: ...
    def list_nodes(
        self, node_type: str | None, limit: int, offset: int, repo_id: int | None
    ) -> object: ...
    def count_nodes(self, node_type: str | None, repo_id: int | None) -> int: ...
    def count_nodes_by_type(self, repo_id: int | None) -> object: ...
    def count_embeddings(self) -> int: ...
    def count_nodes_without_embeddings(
        self, node_type: str | None, repo_id: int | None
    ) -> int: ...
    def list_nodes_without_embeddings(
        self,
        node_type: str | None,
        limit: int,
        offset: int,
        repo_id: int | None,
    ) -> object: ...
    def get_edges(
        self, node_id: str, relationship: str | None, direction: str
    ) -> object: ...
    def batch_get_edges(self, node_ids: list[str], direction: str) -> object: ...
    def get_neighbors(
        self, node_id: str, relationship: str | None, direction: str, limit: int
    ) -> object: ...
    def traverse(
        self, node_id: str, depth: int, relationship: str | None, direction: str
    ) -> object: ...
    def delete_repo(self, repo_path: str) -> object: ...
    def get_ingestion_stats(self) -> object: ...


class _NativeModule(Protocol):
    """Constructor exposed by the separately built native extension."""

    KnowledgeGraph: Callable[[str, int], _NativeGraphHandle]


class _SearchByNameOptions(TypedDict):
    """Keyword options accepted by asynchronous name search."""

    node_type: NotRequired[NodeType | None]
    limit: NotRequired[int]
    repo_id: NotRequired[int | None]


@dataclass(frozen=True, slots=True)
class VectorState:
    """Truthful vector readiness after provider metadata validation."""

    available: bool
    reason: str | None = None
    quarantined_path: Path | None = None


def _json_value(value: object) -> object:
    if isinstance(value, str):
        return cast(object, json.loads(value))
    return value


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)
    directory_fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _quarantine(path: Path) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = path.with_name(f"{path.name}{VECTOR_QUARANTINE_SUFFIX}-{stamp}")
    collision = 1
    while destination.exists():
        destination = path.with_name(
            f"{path.name}{VECTOR_QUARANTINE_SUFFIX}-{stamp}-{collision}"
        )
        collision += 1
    shutil.move(path, destination)
    return destination


class NativeGraph:
    """Synchronous native graph facade with asynchronous search conveniences."""

    def __init__(
        self,
        *,
        database_path: Path,
        vector_path: Path,
        provider_metadata_path: Path,
        provider: ProviderMetadata,
        native_handle: _NativeGraphHandle | None = None,
    ) -> None:
        self.database_path: Path = database_path
        self.vector_path: Path = vector_path
        self.provider_metadata_path: Path = provider_metadata_path
        self.provider: ProviderMetadata = provider
        self._mutation_gate: GraphMutationGate = GraphMutationGate()
        self.vector_state: VectorState = self._prepare_vector_state()
        self._inner: _NativeGraphHandle = native_handle or self._open_native()

        if provider.available:
            _atomic_write_json(
                provider_metadata_path,
                {
                    "schema_version": PROVIDER_METADATA_SCHEMA_VERSION,
                    **provider.to_dict(),
                },
            )

    @property
    def mutation_gate(self) -> GraphMutationGate:
        """Expose the gate to graph execution decorators."""

        return self._mutation_gate

    def _prepare_vector_state(self) -> VectorState:
        if not self.provider.available:
            return VectorState(
                False, self.provider.reason or "embedding provider unavailable"
            )
        if not self.vector_path.exists():
            return VectorState(True)
        try:
            decoded = cast(
                object,
                json.loads(self.provider_metadata_path.read_text(encoding="utf-8")),
            )
        except OSError, json.JSONDecodeError:
            quarantined = _quarantine(self.vector_path)
            return VectorState(
                False, "vector provider metadata is missing or invalid", quarantined
            )
        # Keep quarantine semantics generation-compatible: syntactically valid
        # non-object JSON historically raised on `.get` without moving vectors.
        persisted = cast(dict[object, object], decoded)
        expected = self.provider.to_dict()
        if any(
            persisted.get(key) != expected[key]
            for key in ("provider", "model", "dimension")
        ):
            quarantined = _quarantine(self.vector_path)
            return VectorState(
                False,
                "vector provider metadata does not match active provider",
                quarantined,
            )
        return VectorState(True)

    def _open_native(self) -> _NativeGraphHandle:
        try:
            module = importlib.import_module("scs._scs_native")
        except ImportError as exc:
            raise NativeModuleUnavailableError(
                "scs._scs_native is not installed; build the SCS native extension"
            ) from exc
        native_module = cast(_NativeModule, cast(object, module))
        return native_module.KnowledgeGraph(
            str(self.database_path), self.provider.dimension
        )

    def get_or_create_repo_sync(self, path: str) -> int:
        return self._inner.get_or_create_repo(path)

    def resolve_repo_id_sync(self, path: str) -> int | None:
        return self._inner.resolve_repo_id(path)

    def resolve_node_id_by_qualified_name_sync(
        self, repo_path: str, qualified_name: str
    ) -> str | None:
        """Resolve a retained repository entity for cross-batch edge planning."""

        return self._inner.resolve_node_id_by_qualified_name(repo_path, qualified_name)

    def resolve_repo_path_sync(self, repo_id: int) -> str | None:
        return self._inner.resolve_repo_path(repo_id)

    def get_file_node_map_sync(self, repo_id: int) -> dict[str, str]:
        """Map repository-relative source paths to parser-created file nodes."""

        return cast(dict[str, str], _json_value(self._inner.get_file_node_map(repo_id)))

    def batch_upsert_nodes_sync(self, nodes: list[dict[str, object]]) -> int:
        return self._inner.batch_upsert_nodes(json.dumps(nodes, default=str))

    def delete_edge_sync(self, edge_id: str) -> bool:
        """Remove one obsolete inferred relationship, keeping both nodes."""

        return self._inner.delete_edge(edge_id)

    def batch_upsert_edges_sync(self, edges: list[dict[str, object]]) -> int:
        return self._inner.batch_upsert_edges(json.dumps(edges, default=str))

    def batch_upsert_embeddings_sync(
        self, embeddings: list[tuple[str, list[float]]]
    ) -> int:
        return self._inner.batch_upsert_embeddings(json.dumps(embeddings))

    def flush_vector_index_sync(self) -> bool:
        return self._inner.flush_vector_index()

    def reopened_vectors_contain_sync(self, node_ids: list[str]) -> bool:
        """Confirm a fresh USearch handle contains durable batch vectors."""

        return self._inner.reopened_vectors_contain(node_ids)

    def reopened_vectors_absent_sync(self, node_ids: list[str]) -> bool:
        """Confirm a fresh USearch handle no longer contains removed vectors."""

        return self._inner.reopened_vectors_absent(node_ids)

    def get_all_ingested_files_sync(self, repo_path: str) -> dict[str, str]:
        return cast(
            dict[str, str], _json_value(self._inner.get_all_ingested_files(repo_path))
        )

    def get_all_ingested_file_languages_sync(self, repo_path: str) -> dict[str, str]:
        return cast(
            dict[str, str],
            _json_value(self._inner.get_all_ingested_file_languages(repo_path)),
        )

    def get_file_paths_for_repo_sync(self, repo_path: str) -> list[str]:
        return self._inner.get_file_paths_for_repo(repo_path)

    @graph_read
    def get_node_ids_for_file_sync(self, repo_path: str, rel_path: str) -> list[str]:
        return self._inner.get_node_ids_for_file(repo_path, rel_path)

    @graph_mutation
    def delete_nodes_sync(self, node_ids: list[str]) -> int:
        """Delete a replacement set and persist incremental vector removals."""

        return self._inner.delete_nodes(node_ids)

    @graph_mutation
    def delete_node_sync(self, node_id: str) -> bool:
        return self._inner.delete_node(node_id)

    @graph_mutation
    def delete_ingested_file_sync(self, repo_path: str, rel_path: str) -> int:
        self._inner.delete_ingested_file(repo_path, rel_path)
        return 1

    def delete_ingestion_record_sync(self, repo_path: str, rel_path: str) -> bool:
        self._inner.delete_ingestion_record(repo_path, rel_path)
        return True

    @graph_mutation
    def remove_file_graph_and_vector_sync(self, repo_path: str, rel_path: str) -> int:
        """Remove file graph/vector state while retaining its retry checkpoint."""

        return self._inner.remove_file_graph_and_vector(repo_path, rel_path)

    def delete_ingestion_records_batch_sync(
        self, repo_path: str, rel_paths: list[str]
    ) -> int:
        """Atomically finalize a deletion batch after sidecar durability succeeds."""

        return self._inner.delete_ingestion_records_batch(repo_path, rel_paths)

    def upsert_ingested_file_sync(self, **kwargs: object) -> None:
        self._inner.upsert_ingested_file(**kwargs)

    def acknowledge_ingested_files_batch_sync(
        self, records: list[dict[str, object]]
    ) -> None:
        """Atomically acknowledge hashes only after the vector sidecar is durable."""

        self._inner.acknowledge_ingested_files_batch(json.dumps(records, default=str))

    @graph_read
    def search_by_name_sync(
        self,
        query: str,
        *,
        node_type: NodeType | None = None,
        limit: int = 20,
        repo_id: int | None = None,
    ) -> list[Node]:
        raw = _json_value(
            self._inner.search_by_name(
                query,
                node_type.value if node_type else None,
                limit,
                repo_id,
            )
        )
        return [Node.model_validate(item) for item in cast(list[object], raw)]

    async def search_by_name(
        self, query: str, **kwargs: Unpack[_SearchByNameOptions]
    ) -> list[Node]:
        return await asyncio.to_thread(self.search_by_name_sync, query, **kwargs)

    @graph_read
    def get_node_sync(self, node_id: str) -> Node | None:
        raw = self._inner.get_node(node_id)
        return Node.model_validate(_json_value(raw)) if raw is not None else None

    @graph_read
    def batch_get_nodes_sync(self, node_ids: list[str]) -> list[Node]:
        raw = _json_value(self._inner.batch_get_nodes(node_ids))
        return [Node.model_validate(item) for item in cast(list[object], raw)]

    def list_nodes_sync(
        self,
        *,
        node_type: NodeType | None = None,
        limit: int = 100,
        offset: int = 0,
        repo_id: int | None = None,
    ) -> list[Node]:
        raw = _json_value(
            self._inner.list_nodes(
                node_type.value if node_type else None, limit, offset, repo_id
            )
        )
        return [Node.model_validate(item) for item in cast(list[object], raw)]

    def count_nodes_sync(
        self, *, node_type: NodeType | None = None, repo_id: int | None = None
    ) -> int:
        return self._inner.count_nodes(node_type.value if node_type else None, repo_id)

    def count_nodes_by_type_sync(self, repo_id: int | None = None) -> dict[str, int]:
        return cast(
            dict[str, int], _json_value(self._inner.count_nodes_by_type(repo_id))
        )

    def count_embeddings_sync(self) -> int:
        return self._inner.count_embeddings()

    def count_nodes_without_embeddings_sync(
        self, *, node_type: NodeType | None = None, repo_id: int | None = None
    ) -> int:
        """Count unembedded nodes within the requested graph scope."""

        return self._inner.count_nodes_without_embeddings(
            node_type.value if node_type else None, repo_id
        )

    def get_file_paths_with_missing_embeddings_sync(self, *, repo_id: int) -> set[str]:
        """Return source paths owning nodes absent from the active vector index."""

        count = self._inner.count_nodes_without_embeddings(None, repo_id)
        if count == 0:
            return set()
        raw = _json_value(
            self._inner.list_nodes_without_embeddings(None, count, 0, repo_id)
        )
        nodes = [Node.model_validate(item) for item in cast(list[object], raw)]
        return {
            file_path
            for node in nodes
            if isinstance((file_path := node.metadata.get("file_path")), str)
        }

    @graph_read
    def get_edges_sync(
        self,
        node_id: str,
        *,
        relationship: str | None = None,
        direction: str = "both",
    ) -> list[Edge]:
        raw = _json_value(self._inner.get_edges(node_id, relationship, direction))
        return [Edge.model_validate(item) for item in cast(list[object], raw)]

    @graph_read
    def batch_get_edges_sync(
        self, node_ids: list[str], *, direction: str = "both"
    ) -> dict[str, list[Edge]]:
        raw = cast(
            dict[str, list[object]],
            _json_value(self._inner.batch_get_edges(node_ids, direction)),
        )
        return {
            node_id: [Edge.model_validate(item) for item in edges]
            for node_id, edges in raw.items()
        }

    def get_neighbors_sync(
        self,
        node_id: str,
        *,
        relationship: str | None = None,
        direction: str = "outgoing",
        limit: int = 50,
    ) -> list[Node]:
        raw = _json_value(
            self._inner.get_neighbors(node_id, relationship, direction, limit)
        )
        return [Node.model_validate(item) for item in cast(list[object], raw)]

    @graph_read
    def traverse_sync(
        self,
        node_id: str,
        *,
        depth: int = 2,
        relationship: str | None = None,
        direction: str = "outgoing",
    ) -> list[dict[str, object]]:
        return cast(
            list[dict[str, object]],
            _json_value(self._inner.traverse(node_id, depth, relationship, direction)),
        )

    @graph_read
    def search_by_vector_sync(
        self,
        vector: list[float],
        *,
        node_type: NodeType | None = None,
        limit: int = 20,
        repo_id: int | None = None,
    ) -> list[SearchResult]:
        if not self.vector_state.available:
            return []
        raw = _json_value(
            self._inner.search_by_vector(
                vector,
                node_type.value if node_type else None,
                limit,
                repo_id,
            )
        )
        return [SearchResult.model_validate(item) for item in cast(list[object], raw)]

    @graph_mutation
    def delete_repo_sync(self, repo_path: str) -> object:
        return _json_value(self._inner.delete_repo(repo_path))

    def get_ingestion_stats_sync(self) -> dict[str, dict[str, object]]:
        return cast(
            dict[str, dict[str, object]], _json_value(self._inner.get_ingestion_stats())
        )
