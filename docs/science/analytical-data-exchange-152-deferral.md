# Analytical Data Exchange experiment — deferred adoption (#152)

Date: 2026-12-19. Decision: **SIMPLIFY FURTHER — not adopted; adoption deferred.**
No production MSMCP code, tools, schemas or identifiers change.

## Preserved experiment

The experiment remains preserved on its separate branches and is not merged or
deleted:

- MSMCP experiment `experiment/analytical-data-exchange-msmcp` at
  `d0fdccb423e0b18e852246972b87934d03598958` (contract draft and exporter
  prototype on top of the analytical-evidence contract branch);
- ChromaMCP consumer experiment `experiment/analytical-data-exchange` at
  `212fdff4a6f1a90d4dce94cc9e10bb9cea2a8ed5` (independent consumer/checker);
- review evidence in those checkouts (not adopted into `main`).

## Review outcome

The independent review verified that the prototype runs end to end on a real
synthetic chromatogram fixture and that its bundle digests are deterministic
(identical bundle SHA-256 across runs, differing only in the volatile
`msmcp_created_at` timestamp). It also confirmed useful properties: content
digests, mutation detection and symlink boundary checks.

PR #152 was subsequently revised on 2026-12-18 (`43bc548`) to resolve six
contract-level conformance findings (numeric portability, string conversion
arithmetic, portable spectrum identifiers, deterministic canonicalization,
uncertainty bounds and claim vocabulary) and to clarify version compatibility
and structural evidence binding. Its own revision notes keep adoption **on
HOLD**, and it remains a standalone contract/schema/checker with no MSMCP
producer, consumer or tool integration; the 10k-line contract surface is not
required for the 1.2.0 maintenance candidate.

Earlier independent review of the stacked experiment (on top of that contract)
also confirmed that production adoption is not justified yet:

- the branch-local simplified trace profile and exporter still carry defects
  and incomplete parity with existing MCP responses (review found stale
  `output_artifacts.path`, safe-integer precision bypass
  (`9007199254740993`), underflow (`1e-400`), cross-version schema rejection,
  absolute-path mismatches and a production-undeclared `jsonschema` dependency);
- the MSMCP emitter and ChromaMCP consumer/checker disagree on trace
  schema/null-RT semantics and the consumer drops some identity/bounds fields;
- the exchange bundle adds size and a parallel schema surface without a
  concrete consumer requirement or parity guard over existing tool responses;
- no lossless, versioned mapping from every production response has been
  demonstrated.

## Decision and boundary

Use the existing MCP tool responses directly. Where a consumer needs a portable
artifact, serialize those responses as straightforward JSON under the existing
versioned response fields and provenance; do not introduce a separate exchange
format, new infrastructure, scoring changes or adopted experiment adapters.
Revisit only if a concrete downstream consumer demonstrates a needed exchange
contract with parity tests against production responses. No development time is
spent fixing the experimental format here.
