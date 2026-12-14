---
status: shipped
project: scs
project-root: /Users/leonardo/Repositories/scs
created: 2026-12-13
updated: 2026-12-13
implementation:
  commits: [fa301f2]
owner: code-intelligence
---

# JavaScript query evidence

## Outcome

Make assigned functions, their callers and static package dependencies visible
to the existing [review queries](2026-10-28-code-review-evidence.md). Keep
the public protocol, storage format and provider configuration unchanged.
Reuse the parser revision and derived graph metadata. Never execute manifests.

## Acceptance criteria

- Source positions identify top-level assignments, prototype methods and
  anonymous CommonJS exports. Changed ranges resolve to these declarations.
- References include calls inside nested configuration objects. Inspection
  reports each call site against its source file.
- Literal package registrations link consumers of exported globals to the
  corresponding declaration. Test registrations stay separate from production.
  Removing a dependency removes its inferred references.
- Range impact follows connected paths, excluding unrelated sibling imports.
- Behavior searches surface the app directory check and output cleanup
  function in the first ten results on the validation checkout.

## Verification

Use parser fixtures, real graph ingestion, incremental manifest edits and
query tests. Run the release gate. After installation, refresh the Meteor
index and repeat the original probes against the running service.
Report ranking separately because provider output can vary.

## Verification results

`just verify` passed with 707 Python tests and 177 Rust checks. Two opt-in
Rust benchmarks were skipped. On the refreshed checkout, `query_code`
resolved the constructor, assigned methods and anonymous CommonJS export.
Inspection and references agreed on six test calls and two production calls.
Impact found both registered test files. The app directory change returned
10 dependents and no unrelated test targets. Both original behavior queries
ranked the intended implementation first when idle. An alternate wording
about the CLI still missed the app directory function. Under concurrent
indexing, four discovery probes degraded. Dynamic manifests remain out of scope.
