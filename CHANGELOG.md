# Changelog

## 0.9.3 - 2026-12-13

- Group uncached document inputs by length to reduce embedding batch padding.
  Preserve node order, request limits and interactive query priority.

## 0.9.2 - 2026-12-13

- Reuse identical document embeddings across warm indexing jobs within a
  project generation. Preserve separate vector records for every node.
- Give interactive embedding queries priority before the next background
  HTTP request. Keep request waits bounded.
- Add a [synthetic throughput benchmark](docs/indexing.md#measure-http-embedding-throughput)
  for OpenAI-compatible embedding endpoints.

## 0.9.1 - 2026-12-13

- Request the configured reduced embedding dimension for documents and queries
  on compatible Qwen3-Embedding-8B endpoints. Keep default requests unchanged.
  See [configuration](docs/configuration.md) before changing existing indexes.

## 0.9.0 - 2026-12-13

- Index assigned JavaScript functions, prototype methods and anonymous CommonJS
  exports. Attribute nested calls to their enclosing functions.
- Link calls to exported globals through literal Meteor package registrations.
  Recognize JavaScript and TypeScript files ending in `_tests` as test candidates.
- Report incoming inspection locations in the caller file. Follow connected
  symbol paths for range impact and stop at file-level consumers.
- Give implementation candidates space in reranked natural-language searches.
- Refresh existing repositories with `scs index <repo-path>` to update derived
  JavaScript and TypeScript evidence. No database migration is required.

## 0.8.2 - 2026-12-07

- fix(deps): remediate Python and Rust security advisories by raising direct
  minimums (`aiohttp>=3.14.4`, `mcp>=2.2.0`, `pytest>=9.0.3`,
  `serde_json = "1.0.157"`) and updating locked packages (`aiohttp`, `mcp`,
  `cryptography`, `filelock`, `virtualenv`, `pyjwt`, `multidict`,
  `opentelemetry-api`, `serde_json`, `anyhow`, `cxx`, and `rustix`)

## 0.8.1 - 2026-12-05

- fix(indexing): resolve planned `INHERITS` and `IMPLEMENTS` edges across all
  parsed files before receiver-member lookups and skip unpersisted or superseded
  node IDs in pre-commit graph lookups (`_base_type_ids`, `_reexports_for_file`,
  `_node_qname`, and `resolve`) so `tsg::Store::get_edges` never rejects
  unpersisted nodes during structural planning
- test(indexing): align `FakeGraph` and property-test graph doubles with
  `NativeGraph` by rejecting unknown node IDs in `get_edges_sync`, and add
  fresh and incremental receiver-inheritance regression tests

## 0.8.0 - 2026-11-26

- feat(cli): add `scs upgrade` (`--check`, `--version`, `--force`) for
  checksum-verified, HTTPS-only in-place upgrades and rollbacks from GitHub
  Releases with cooperative daemon shutdown under lifecycle locks
- test(integration): disable host reranker configuration leakage in the
  agentic query integration fixture

## 0.7.2 - 2026-11-26

- fix(storage): deduplicate multi-relationship neighbor IDs in
  `KnowledgeGraph::get_neighbors` before calling `tsg::Store::get_nodes` and
  switch `KnowledgeGraph::traverse` to shortest-path BFS so `UNDERSTAND` and
  `RELATIONSHIPS` traversals never fail when two relationship types share endpoints
- perf(tsg): use unfiltered USearch search for single-scope queries and
  key-only `filtered_search` with lazy node hydration for filtered queries
  instead of loading and JSON-parsing all nodes on every vector search
- fix(search,query,config): cap reranker candidates (`MAX_RERANK_CANDIDATES = 64`,
  `BALANCED_RERANK_CANDIDATES = 24`) to prevent HTTP 422 `too many documents`
  errors in `thorough` mode, surface structured reranker HTTP error details,
  and adjust `fast`/`balanced`/`thorough` query and decision timeouts
- fix(contracts): raise `MAX_DOCUMENT_BYTES` to `256 KiB`, add basename-prefiltered
  catalog scanning up to `2,048` files / `16 MiB`, and ignore cross-repo links
  during unrelated `specs/`/`decisions/` backlink scans while preserving strict
  containment on symlinks, sources, explicit contracts, and `superseded-by`
- fix(parser,indexing): resolve monorepo Python sub-package imports and
  `__init__.py` re-exports, add lexical receiver-type inference for Python and
  TypeScript (`qualifier.method()` via typed params, constructors, factory
  return types, and class fields), and bump `STRUCTURAL_EDGE_SCHEMA_VERSION`
  (`parser_version = 3`) for automatic index upgrade

## 0.7.1 - 2026-11-25

- fix(parser,indexing,contracts): unwrap top-level & revealing-module JS IIFEs,
  extract 2-segment `window.*` globals & `Object.assign(window, ...)`
  providers (filtering standard DOM globals), extract
  `new URL(..., import.meta.url)` asset imports and HTML `<script src>` edges,
  resolve root-relative `/...` & `?raw` specifiers, and raise contract source
  scanning limit to avoid `"oversized"` contract gaps on large code files
- fix(impact,query): raise `REVIEW_DEPTH` to 3, bridge non-`FILE` intermediate
  nodes via `CONTAINS` to owning files across hops >= 1, upgrade file-path
  `IMPACT` traversal to 3-hop BFS with `dependency_paths`, and compute
  transitive `test_targets` across all reachable dependents before slicing
- fix(indexing,query): preserve `(start_line, end_line)` on reconciled JS/TS
  import edges, fall back non-`FILE` reference lines to symbol spans, and bump
  `STRUCTURAL_EDGE_SCHEMA_VERSION` (`parser_version = 2`) to auto-upgrade
  pre-`0.7.1` indexes during ingestion and `refresh_dirty`
- fix(query): deduplicate `evidence.files` by `file_path` (folding repeated
  `unresolved_range` hunks into `ranges` / `unresolved_ranges`) before computing
  `total_counts` and applying `limit`

## 0.7.0 - 2026-11-25

- feat(parser,indexing): resolve symbol-level call sites (`calls`), named/default
  ESM & CommonJS imports (`imports_named`, `imports_default`), JSX component
  renders (`renders`), heritage (`extends`, `implements`), and TypeScript type
  references (`type_references`) with exact `start_line`, `end_line`, and
  `enclosing_symbol` metadata while filtering false-positive coarse `IMPORTS`
- feat(query,impact): enforce `request.limit` across all evidence buckets with
  `total_counts` (including un-sliced `IMPACT`/`INVENTORY` totals) and
  `truncated`, rank results by specificity tier and hop distance, and populate
  `test_targets` across dependency playbooks (`IMPACT`, `REFERENCES`,
  `RELATIONSHIPS`, `UNDERSTAND`) while keeping `DISCOVER` `not_assessed`
- feat(mcp,orchestration): add optional `include_signatures` and
  `include_snippets` flags on `query_code` for compact declaration headers and
  trimmed 1–2 line call-site excerpts after limit slicing
- feat(orchestration): add optional explicit `playbook` override on
  `query_code` to bypass classifier latency while validating anchor eligibility
- feat(indexing): resolve multi-hop barrel re-exports (`export { ... } from`,
  `export * from`, `export default`) with cycle protection and extract generic
  HTTP route (`http_route`) and `window.*`/`globalThis.*`/`commands` RPC
  (`rpc_bridge`) cross-boundary edges
- feat(indexing,daemon,mcp): add `diff_impact` git-diff range collection and
  `refresh_dirty` synchronous daemon freshness before `query_code` execution

## 0.6.1 - 2026-11-24

- fix(query): traverse incoming `IMPORTS` via the symbol's enclosing `File`
  node in `Playbook.REFERENCES` and support `file_paths` narrowing with
  `symbol_name`
- fix(indexing): resolve extensionless JS/TS imports and `tsconfig.json`/
  `jsconfig.json` `paths`/`baseUrl` aliases, avoid sibling-stem `File`
  `qualified_name` collisions (e.g., `Button.css` vs `Button.tsx`), and
  reconcile missing JS/TS `IMPORTS` edges incrementally without re-parsing
  unchanged files
- fix(query,config): raise `balanced` (`1.5s`) and `thorough` (`2.5s`)
  classifier budgets and `decision_timeout_seconds` default (`1.5s`, max `5.0s`)
  with a `5.0s` POST socket timeout so parallel queries under serialized
  external decision services do not trigger `classifier_timeout`

## 0.6.0 - 2026-11-24

- feat(parser): add native Java (`.java`) ingestion and test-path detection
- feat(parser): support JS/TS variant extensions (`.cjs`, `.mjs`, `.cts`, `.mts`,
  `.mjsx`, `.es6`, `.jsm`), CommonJS/ESM extraction, relative import
  resolution, and incremental re-indexing when language classification changes
- refactor(storage): incorporate TSG (`crates/tsg`) in-tree and replace
  unmaintained `chrono` with stdlib UTC RFC 3339 timestamp formatting
- fix(config): prevent local model selection, downloads, and local model cache
  creation when external providers are configured (`SCS_OPENAI_API_KEY`,
  `$SCS_HOME/config.toml` precedence, and strict `model_profile = "external"`)
- fix(evals): preserve nested review smoke failures

## 0.5.0 - 2026-11-14

- feat(models): bundle local defaults while preserving external providers
- Add verified first-use downloads, offline operation, and one bounded native
  worker for Qwen embeddings, Qwen reranking, and English Laya on supported Macs.
- Preserve existing custom external providers and support explicit mixed roles.
- Provide repeatable installed-model smoke checks with OS network denial.
- Physical 16 GB hardware qualification remains unverified.

## 0.4.1 - 2026-11-12

- fix(indexing): exclude vendored dependencies regardless of tree size
- security: update TSG and bundled SQLite to resolve RUSTSEC-2026-0459
- docs: explain reconciliation of previously indexed dependency files

- docs: polish the readme and document kev decision model setup
- docs: clarify decision configuration upgrade order and disposable installer isolation

## 0.4.0 - 2026-10-28

- **Breaking (configuration):** replace the old decision-model selector with the
  external service's exact model ID. Upgrade the service to support
  model-qualified readiness before upgrading SCS. Omit `decision_model` or set
  it to `"disabled"` for deterministic routing.
- **Breaking (routing metadata):** external decisions report
  `routing.provider = "external"`; `routing.model` carries the configured identity.
- refactor: configure external decision models and verify model-qualified readiness
- test(review): provide `just smoke-review` for fresh installed MCP validation

## 0.3.0 - 2026-10-28

- fix(query): verify exact names on full search pages and preserve broad exploration

- feat(query): report assessed, empty, partial, unavailable, and unassessed review aspects

- feat(query): resolve missing investigation anchors without guessing ambiguous symbols

- feat(review): retrieve explicitly linked contracts with lifecycle evidence

- feat(review): explain changed-symbol impact and static test candidates

## 0.2.5 - 2026-10-26

- fix(indexing): stop traversal at nested Git repositories
- fix(indexing): allow independent ingestion of nested Git roots

## 0.2.4 - 2026-10-26

- fix(reranking): honor configured exact trusted hosts

## 0.2.3 - 2026-10-09

- fix(query): clarify inventory routing for missing-anchor goals
- fix(query): constrain classifier choices to eligible anchored workflows
- fix(query): prioritize declarations in bounded file inspection
- fix(evaluation): distinguish capped evidence from degraded query execution
- test: broaden query evaluation with natural goals and missing anchors
- docs: explain efficient readiness checks and partial query results

## 0.2.2 - 2026-10-01

- feat(cli): add safe uninstall with optional state purge and manual MCP cleanup
- test: synchronize startup-grace coverage with job polling

## 0.2.1 - 2026-09-25

- feat: route optional Laya decisions through a configurable choice API
- docs: label historical specs and decisions with lifecycle status and successors
- docs: replace obsolete proxy and OMLX setup guides with current references
- docs: simplify the README and clarify classifier resource use, embedding
  requirements, and platform support
- docs: point release installer examples at 0.2.1

## 0.2.0 - 2026-09-23

- **Breaking (MCP):** replace the seven read tools (`search_code`,
  `graph_context`, `get_related`, `list_symbols`, `inspect_file`,
  `find_references`, `regression_risk_report`) with `query_code`; keep internal
  service routes and four repository lifecycle tools. See the
  [migration guide](docs/query-code-migration.md).
- feat(query): replace the optional ONNX classifier with a pinned native MLX
  checkpoint and warm its GPU worker before serving decisions
- feat(query): add bounded `query_code` orchestration with optional local Laya
  routing
- fix(indexing): resolve Python imports from `src/` layouts to indexed symbols
  so IMPACT can report graph-backed test targets after reindexing
- fix(evaluation): score node-list source paths and audit unified-query
  relevance judgments across all seven playbooks
- fix(cli): list saved project indexes without starting reconciliation

## 0.1.22 - 2026-09-22

- fix(indexing): bound semantic signatures and embedding requests while
  preserving actionable provider error details

## 0.1.21 - 2026-09-22

- feat(cli): list, delete, and fully reingest projects through stable numeric
  catalog IDs or repository paths

## 0.1.20 - 2026-09-22

- feat(providers): replace product-specific local model-server settings with a
  single OpenAI-compatible embedding and reranking transport

## 0.1.19 - 2026-09-21

- feat(parser): add native Go ingestion for packages, imports, types,
  interfaces, embedding, fields, functions, methods, values, calls,
  documentation, generics, and cyclomatic complexity
- build: bound local Cargo artifacts by disabling incremental caches and
  retaining only line-table debug information

## 0.1.16 - 2026-09-15

- fix(search): accept omitted or null optional query lists at the public service
  boundary, so default MCP search calls succeed while invalid list values remain
  rejected

## 0.1.15 - 2026-09-14

- feat(search): add bounded multi-query retrieval, explicit search modes,
  per-result query evidence, stage timings, and truthful enrichment degradation
- feat(readiness): expose structural and semantic readiness, redacted scoped
  job progress, retry guidance, and bounded read-only job observation
- feat(risk): batch dependent hydration and return bounded completeness,
  timings, and direct evidence for deduplicated test targets
- feat(metrics): persist content-free daemon operation aggregates with HMAC
  repository identities, owner-only storage, retention bounds, corruption
  recovery, fail-open behavior, and a machine-readable CLI report
- docs: add a reusable SCS-first workflow skill and evidence-backed analysis of
  recent Codex productivity patterns

## 0.1.14 - 2026-09-09

- feat(mcp): durably forget indexed repositories through an idempotent deletion
  operation

## 0.1.13 - 2026-09-08

- fix: allow upgrades to proceed after an exited daemon remains as a zombie
  child of its MCP bridge

## 0.1.12 - 2026-09-08

- fix: resolve reference lookups through lazily opened project stores
- test: cover available and unavailable reference results through SCSWire and
  FastMCP

## 0.1.11 - 2026-09-08

- fix: keep the SCSWire control plane reachable while recovered durable work is
  active and move native graph opening off the event loop
- fix: make upgrades cancel indexing cooperatively, wait for writer-lock
  release, and abort before replacing an installation when shutdown fails
- perf: delete stale file batches with one native vector-accelerator rebuild

## 0.1.10 - 2026-09-08

- feat: fuse semantic and lexical code search with deterministic reciprocal
  rank fusion and optional fail-open oMLX reranking
- feat: add opt-in compact search results and a versioned relevance, payload,
  and latency evaluation suite
- refactor: activate reranking only through an explicitly configured model,
  with no model selected for new installations

## 0.1.9 - 2026-09-05

- fix: allow explicitly trusted OMLX hosts while keeping loopback-only defaults

## 0.1.8 - 2026-09-05

- Consume TSG 0.2.3, which updates changed vectors in the existing search index
  instead of rebuilding the full corpus after every embedding or metadata batch.
- Preserve committed vectors, generation checks, sidecar persistence, and recovery
  when an accelerator update fails; no model or stored-format change is required.

## 0.1.7 - 2026-09-05

- fix: preserve indexed source alias identities through MCP inspection,
  incremental ingestion, regression risk, and reference lookup validation

## 0.1.6 - 2026-09-05

- fix: retain distinct in-repository symlink paths through ordinary, forced, and
  incremental ingestion while consistently rejecting external or excluded targets
- fix: report the cumulative number of embeddings created across ingestion batches

## 0.1.5 - 2026-09-05

- perf: delete replaced ingestion nodes in one native transaction and accelerator rebuild

- test: wait for the requested isolation-test job with a bounded completion deadline

- fix: use indexed qualified-name relationship lookups through the upstream TSG
  attribute-query fix, avoiding repeated full graph scans during ingestion

## 0.1.4 - 2026-09-05

- fix: retain repeated parsed entity occurrences with unique deterministic IDs
  and associate each occurrence with its own embedding
- test: add generated anonymized fixtures for real-world identity collisions
- test: accept Linux reset semantics when closing incomplete socket frames

- fix: detect repeated edits to already-dirty files during automatic reindexing
- fix: close idle daemon clients on shutdown while draining active requests
- fix: preserve sockets when ownership probing fails without connection refusal
- fix: resume force indexing from job acknowledgements instead of old source hashes
- deps: upgrade TSG to v0.2.1 for adaptive-search fallback, scope integrity, and
  literal name-search fixes

## 0.1.3 - 2026-09-04

- refactor: remove foreign-product provenance and compatibility assumptions
- docs: describe SCS exclusively through standalone product contracts

## 0.1.2 - 2026-09-04

- fix: keep the daemon observable until durable background jobs are terminal

## 0.1.1 - 2026-09-04

- feat: route all SCS graph and embedding persistence through TSG 0.2
- feat: replace launchd and TCP MCP services with lazy per-harness stdio bridges
- feat: package SCS as one native wheel with a verified cross-platform installer
- ci: add stable GitHub Releases with checksums, SBOMs, and attestations
- security: upgrade PyO3 to 0.29.2 and refresh yanked WebAssembly transitive locks
- fix: migrate the MCP host and public contracts to MCP SDK 2.1.1
- ci: install the pinned task runner and enforce a clean RustSec audit

The `v0.1.0` tag failed its clean-install release gate and did not publish a
GitHub Release. Per the immutable-tag policy, `v0.1.1` is the first published
SCS release.

## 2026-08-27

- feat: use local OMLX for semantic code embeddings

## 2026-08-26

- fix: harden MCP graph and reference contracts

## 2026-08-05

- fix: preserve graph state when rejecting invalid embedding dimensions
- ci: enforce strict Python types before commit
- remove: reduce MCP surface to essential code intelligence tools
- remove: retire file summarization

## 2026-07-15

- feat: establish independent SCS service contracts
- feat: isolate the native parser and code-only graph store
- feat: add independent providers, durable indexing, watchers, and code search
- feat: add bounded SCSWire framing, routing, events, and Unix socket transport
- feat: add the standalone daemon, explicit indexing CLI, and launchd lifecycle
- feat(mcp): serve SCS code intelligence independently
- feat: publish generation-scoped proxy and daemon ownership records
- fix: preserve live foreign sockets during stale-owner detection
- fix: emit machine-readable unavailable status when the daemon is stopped
- test: enforce empty-index, runtime isolation, source read-only, bounded
  transport, restart ownership, RSS, indexing, and query convergence gates
