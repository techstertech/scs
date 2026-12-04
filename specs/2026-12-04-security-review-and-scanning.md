---
status: proposed
project: scs
created: 2026-12-04
updated: 2026-12-04
owner: code-intelligence
---

# Security review and scanning in SCS

## Outcome

A reviewer can take a scanner finding and see where to investigate it,
which code depends on it, and which tests could verify a fix. The first pilot
adds this context to existing scanner findings. Later work can evaluate native
checks for repository-specific security rules.

## Current capabilities

SCS indexes symbols and structural relationships, including calls, imports,
and references. The `query_code` impact playbook starts from source ranges and
returns dependency paths and candidate tests. It can also retrieve explicitly
linked specifications and decisions. Results include coverage for the bounded
investigation. [Graph model](../crates/scs-core/src/node_types.rs) ·
[Query behavior](../docs/mcp-tools.md#code-queries) ·
[Shipped review evidence spec](2026-10-28-code-review-evidence.md)

The index updates as SCS observes changes in an enrolled repository. It can
lag the checkout. A scanner finding needs a revision match and fresh index
evidence before SCS can attach reliable context. Test candidates indicate
static dependencies. [Index updates](../docs/indexing.md#automatic-reindexing)

## Proposed pilot

Use a read-only companion command for one enrolled repository and one scanner.
Provide the scan commit and a local SARIF (Static Analysis Results Interchange
Format) report from an existing scan. CodeQL and Semgrep are possible report
producers. [CodeQL output](https://docs.github.com/en/code-security/concepts/code-scanning/codeql/codeql-cli) ·
[Semgrep output](https://docs.semgrep.dev/semgrep-appsec-platform/json-and-sarif)

```text
SARIF finding + scan commit
            |
            v
   Verify the revision and source location
            |
            v
   Resolve the symbol and run SCS impact analysis
            |
            v
   Finding + dependency paths + linked policies + candidate tests
```

1. Require a clean checkout at the scan commit. Start with an index built for
   that fixed snapshot and wait for its indexing job to complete. Require
   agreement when the report supplies a revision.
2. Resolve the finding's primary file to a repository-relative path. Convert
   the report's line range to SCS's zero-based, inclusive range. Use the
   existing impact query with this range.
3. Attach the matched symbol, supporting dependency paths, candidate tests,
   and linked requirements when available. Identify the scanner, rule, and
   scan commit in each enriched record. Attribute severity to the scanner.
4. Keep findings visible when context is stale, ambiguous, or unavailable.
   Give the reason. Carry forward partial coverage and truncation from SCS.

The pilot produces advisory output for a reviewer. If SCS is unavailable, the
reviewer can continue with the original scanner report. A later iteration can
group alerts by symbol to show where one change may address several findings.

## Security and data handling

Treat the report as untrusted data. Set input size and result limits. Reuse
repository path validation and accept locations inside the enrolled checkout.
Use a fixed goal and validated location anchors when querying SCS.

Process reports locally. Verify that the effective SCS provider settings keep
source and query data on the host. Use an allowlist of structured report fields
for output and logs. Redact any credential values before rendering output.
[Provider configuration](../docs/configuration.md#model-profile-selection)

## Further scanner ideas

- **Repository policy rules.** Flag a new direct import of an admin module
  from code designated as public handlers. Use a versioned rule with explicit
  path boundaries and report the resolved import and source line. This is a
  candidate for the first native check.
- **Changes to security controls.** When a pull request changes a permission
  check, show dependent handlers, linked requirements, and candidate tests.
  With a framework adapter, compare route registrations across revisions to
  detect removed authorization middleware on supported routes.
- **Dependency advisories.** Join lockfile findings from OSV-Scanner with
  indexed imports. Show observed uses in application and test code. Record
  unresolved usage and retain any call evidence provided by the scanner.
  [OSV-Scanner source scanning](https://google.github.io/osv-scanner/usage/scan-source)
- **Similar code review.** After fixing a sensitive field logged by one
  handler, use search to find similar handlers. Use a rule or reviewer
  confirmation to verify each candidate. [SCS search](../src/scs/indexing/search.py)
- **Native data-flow checks.** Start with one language and one rule, such as
  finding a credential that can reach a logger before redaction. Model how
  values move through assignments and calls. This requires value-flow facts
  beyond the existing symbol graph. [CodeQL data-flow model](https://codeql.github.com/docs/writing-codeql-queries/about-data-flow-analysis/)

## Pilot acceptance criteria

The following checks are planned for the pilot.

| Observable behavior | Verification method |
| --- | --- |
| A finding at a valid source location resolves to the expected symbol. | Generate a report with findings at the first and last lines of known symbols. Compare the matches with the indexed source. |
| The report shows a supported dependency path, a linked policy, and candidate tests when that evidence exists. | Index a generated repository with a known caller, policy link, and test. Compare each reported item with its source. |
| A stale index, mismatched revision, unsupported location, or ambiguous symbol leaves the finding visible with a reason. | Use an out-of-date index, a report from an earlier commit, and findings with missing, out-of-repository, and ambiguous locations. |
| Limited analysis is visible in the output. | Use a query that truncates evidence and check the reported coverage. Repeat with an unavailable index. |
| Report content stays within the local review boundary. | Use a synthetic credential in an input message. Check that output, logs, and captured query inputs omit its value. |

Evaluate the pilot on reviewed findings from one repository. Compare each
enriched result with the original report. Record symbol mapping errors and
whether the evidence helps a reviewer select a fix location or a test. Use
those results to decide whether to expand report support or add a native rule.
