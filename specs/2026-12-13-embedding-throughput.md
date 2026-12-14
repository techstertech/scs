---
status: shipped
project: scs
project-root: /Users/leonardo/Repositories/scs
created: 2026-12-13
updated: 2026-12-13
implementation:
  commits: [b971229]
owner: indexing
---

# Reduce repeated embedding work

## Outcome

Reduce redundant model requests during full and incremental indexing. Keep
[storage](2026-09-04-tsg-storage-integration.md), complete-file checkpoints,
provider trust, public interfaces and search semantics unchanged.

## Acceptance criteria

- Submit identical document text once per warm cache entry, including across
  edits in the same project generation. Preserve every node and vector order.
- Bound memory. Retain digests and compact vectors, excluding source text.
  Never reuse results across projects, model identities or dimensions.
  Forget entries on deletion and before a forced rebuild.
- A failed provider request cannot populate invalid entries or acknowledge
  incomplete files. Queries bypass document reuse and take precedence over
  subsequent background requests.
- Measure throughput and concurrent query latency with synthetic input. Keep
  existing concurrency and batch defaults unless measurements justify a change.

## Verification

Exercise duplicate inputs, edits, eviction, failure and mixed query traffic.
Measure a cold and warm repository workload. Run the release checks. Upgrade
only after the previous release completes all seven active indexes. Confirm
the installed version and vector counts after startup.

## Verification results

`just verify` passed with 720 Python tests and 177 Rust checks. Two opt-in
Rust benchmarks were skipped. The simulated provider received 17,994 unique
inputs for 21,469 nodes and one new input for a 158-input warm edit.
Tests covered identity isolation, eviction, partial responses, vector order
and query priority. All seven indexes completed before upgrading to 0.9.2
and retained matching counts after startup.

`uv run --frozen python scripts/benchmark-embeddings.py --run` measured 10.69
mixed and 20.37 grouped documents per second at 32 inputs with one client.
All four 128-input HTTP cases failed because the server rejected that size.
A mixed two-client trial delayed the concurrent query by 5.9 seconds.
The 0.9.3 follow-up groups misses within each indexing chunk without changing
the 32-input default. Two repeated synthetic trials measured 6.13 seconds
grouped versus 12.12 and 12.26 seconds mixed. The implementation processed
one mixed chunk in 6.34 seconds. These timings do not predict a full rebuild.
