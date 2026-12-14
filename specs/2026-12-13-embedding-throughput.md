---
status: validating
project: scs
project-root: /Users/leonardo/Repositories/scs
created: 2026-12-13
updated: 2026-12-13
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
