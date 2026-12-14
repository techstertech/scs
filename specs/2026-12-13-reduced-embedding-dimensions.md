---
status: shipped
project: scs
project-root: /Users/leonardo/Repositories/scs
created: 2026-12-13
updated: 2026-12-13
implementation:
  commits: [df0a3f0]
owner: indexing
---

# Reduced Qwen embedding dimensions

## Outcome

Use the existing [compatible transport](../decisions/2026-09-22-use-openai-compatible-local-inference.md)
and model with smaller vectors. Preserve public interfaces, storage formats,
credentials and endpoint trust. Leave the default dimension unchanged.

## Acceptance criteria

- For Qwen3-Embedding-8B and its configured 4-bit variant, a reduced dimension
  applies to every document batch and query. Reject mismatched responses.
- Default-size requests and unrelated providers keep their existing payload.
- The local deployment uses 1,024 dimensions. All reachable enrolled repositories
  regain structural and semantic search. Preserve the old stores for rollback.
- Verify symbol references, impact and both behavior searches on Meteor.

## Verification and rollout

Run adapter tests and a synthetic live check before the release gate. Publish
the verified tag. Stop the old writer before backing up its stores. Verify
backup hashes and restoration before switching. Use separate stores because
the native database validates its dimension on open. Rebuild from the original
repository paths. Do not enroll missing directories. To roll back, stop the
writer, restore the prior configuration and matched stores, then check readiness.

## Verification results

`just verify` passed with 711 Python tests and 177 Rust checks. Two opt-in
Rust benchmarks were skipped. Live synthetic document and query requests
returned 1,024 values. The external backup passed 60 checksum comparisons
and a restoration check. All seven reachable registrations retained their IDs.
After a follow-up for concurrent edits, `get_graph_stats` reported both search
modes ready and matching node, embedding and vector counts for every project.
Two unavailable paths were skipped. See the [query evidence](2026-12-13-javascript-query-evidence.md)
for the post-switch search results.
