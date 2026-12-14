# Indexing and project management

SCS starts with an empty index. Repositories are enrolled only through an
explicit CLI, MCP, or client request. Indexing is durable background work.
`scs status` reports daemon state. Use `get_graph_stats` with the repository path
to check indexing progress and structural and semantic readiness.

## Repository boundaries

Index each Git repository explicitly. Discovery traverses ordinary source
folders but stops at nested roots marked by a `.git` directory or file.
This includes submodules and linked checkouts. A parent request never enrolls
its nested repositories. Individual-file requests cannot bypass this boundary,
including through source aliases.

Parent and child repositories can be enrolled independently in either order.
Normal subdirectories without their own Git marker remain part of the parent.
Filesystem fallback prunes nested roots before descent and never follows
directory symlinks, which prevents traversal cycles. Git metadata is excluded.

After upgrading, run `scs index <parent-path>` to remove previously
indexed nested files. Child indexes remain independent and are preserved.

## Supported files and limits

Files supported by a native parser are indexed structurally. Other regular
UTF-8 text files—including `Dockerfile`, dotfiles, extensionless files, and
configuration formats—are indexed as file-level text for lexical and semantic
search. Git ignore rules remain authoritative; common dependency, cache, VCS,
and build directories are always skipped. This includes `vendor/` at any
depth, regardless of size. Large generated directories are additionally
pruned when they cross a resource limit. Binary and oversized files are not indexed.

The default ingestion limits can be changed with environment variables:

- `SCS_INDEX_TEXT_FALLBACK` enables or disables non-parser text ingestion.
- `SCS_INDEX_MAX_FILE_BYTES` limits each indexed file (default 1 MiB).
- `SCS_INDEX_TEXT_SAMPLE_BYTES` controls bounded UTF-8 detection (default 8 KiB).
- `SCS_INDEX_LARGE_DIR_FILES` sets the large-directory file threshold (default 10,000).
- `SCS_INDEX_LARGE_DIR_BYTES` sets the aggregate-size threshold (default 512 MiB).

The text sample size must not exceed the maximum file size.

Use `scs index <repo-path>` after upgrading to remove old dependency entries
and finish missing embeddings. This reconciles the index and preserves source.
`scs reindex` forces a frozen file snapshot and does not sweep excluded paths.

## Reuse document embeddings

The daemon reuses vectors when the exact model input is unchanged within the
same project generation, provider, model and dimension. The cache keeps
digests and up to 64 MiB of packed vectors, with a limit of 16,384 entries
across all projects. Eviction and daemon restarts make subsequent requests
cold. Project deletion and forced reindexing clear the project's entries.

SCS groups uncached inputs by character count within each indexing chunk
to reduce padding. It restores the original order before storage.
Every node retains its own vector record and complete-file checkpoint checks.
Interactive queries bypass this cache. The HTTP adapter admits queries during
an active document request and waits for them before starting the next one.
The server controls execution order for requests already in flight.

## Measure HTTP embedding throughput

When the configured `openai_compatible` endpoint is idle, run
`uv run --frozen python scripts/benchmark-embeddings.py --run` from the checkout.
This sends 3,072 generated documents and 12 synthetic queries. It reads no
repository content and leaves the index and settings unchanged.

Each JSON line reports one trial with 256 documents, batch size 32, 64, or 128,
one or two independent document clients, and mixed or length-sorted input.
Compare successful documents per second with the latency of one concurrent
query from a separate client. A null `query_ms` or positive `batch_errors`
indicates a failed request. The script finishes the matrix and exits nonzero
on failure. Repeat before drawing conclusions about interactive latency.
The benchmark measures provider traffic only, excluding indexing and storage.

## Automatic reindexing

SCS automatically reconciles every active enrolled project from Git-visible
state. Each daemon start queues a full discovery pass, which uses stored hashes
to parse and embed only changed files and removes stale file graphs. Subsequent
polls fingerprint `HEAD`, Git porcelain status, and dirty-path metadata,
covering commits, branch switches, repeated staged and unstaged edits,
deletions, and non-ignored untracked files. Nanosecond modification/change
times and file identity detect edits even when a path's Git status stays
unchanged. Polling reads metadata without reading whole source files or
following symlink targets. Ignored files do not trigger work; ingestion still
verifies source content hashes.

Active repositories are checked every 2 seconds. Unchanged repositories back
off exponentially to 30 seconds; any change resets the interval to 2 seconds
and is debounced for 500 ms. Durable jobs coalesce per project and the single
job runner bounds indexing concurrency. The behavior is configurable with:

- `SCS_AUTO_REINDEX_ENABLED` (default `true`).
- `SCS_AUTO_REINDEX_ACTIVE_SECONDS` (default `2`).
- `SCS_AUTO_REINDEX_IDLE_SECONDS` (default `30`).
- `SCS_AUTO_REINDEX_DEBOUNCE_SECONDS` (default `0.5`).
- `SCS_AUTO_REINDEX_GIT_TIMEOUT_SECONDS` (default `10`).

The idle interval must be at least the active interval. Disabling automatic
reindexing does not affect explicit `scs index` or `scs reindex` requests.

## Project commands

Manage enrolled projects with stable numeric IDs:

```bash
scs list
scs list --json
scs reingest 3
scs delete 3
```

`scs list` reads the saved index directly and does not start the daemon or
schedule reconciliation. Its state column describes saved index availability.

`delete` and `reingest` also accept a repository path. Both return a durable
job acknowledgement immediately. Deletion removes only SCS-owned derived
state; it never modifies repository source. A deleted numeric ID is never
reused.

For Python projects using a `src/` layout, a full `scs reindex <repo-path>`
connects previously unresolved imports to indexed symbols. The `IMPACT` query
playbook then reports test targets only when the graph contains a dependency
edge.

## Diagnostics

The service has no graphical interface. Use `scs status`, `scs doctor`, logs,
SCSWire, or MCP index statistics for operational visibility. `scs status` is
non-mutating; commands that require the daemon start it lazily and hold a
temporary lease.

`scs metrics --days 7 --json` reports daemon-wide hourly operation aggregates
without query text, source text, file paths, job payloads, or results. Metrics
use an HMAC repository identity, retain at most 30 days, and live in owner-only
`metrics.db` and `metrics.key` files under `SCS_HOME`.

## JavaScript package references

SCS indexes top-level function assignments, prototype methods and anonymous
CommonJS exports. Refresh older indexes with `scs index <repo-path>`. Unchanged
JavaScript and TypeScript files with an old parser revision are parsed again.

For sibling packages under `packages/`, SCS matches literal `api.use` and
`api.export` registrations with calls in files listed by `api.addFiles` or
`api.mainModule`. The package directory supplies the dependency name.
Test and runtime scopes are separate. Calls can reference the global directly,
a static method, or a prototype method when the parser infers its receiver.
These are static candidates. SCS does
not execute manifests, evaluate platform conditions or resolve dynamic lists.
Ambiguous providers are skipped. Inspection gives incoming call sites in the
calling file using zero-based lines.
