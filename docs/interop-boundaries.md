# Interoperability boundaries: MassFlow, ChromaMCP and MassPilot

Assessed on 2026-12-17 for the MSMCP 1.1.0 release candidate. This is a boundary
record, not a claim of analytical validation or of downstream adoption.

MSMCP is an offline, local stdio server. Its reusable scientific primitives
(`msmcp.comparability`, `msmcp.background_evidence`, `msmcp.acquisition_evidence`,
`msmcp.scoring`) are importable without MCP, report rendering or network access.
No boundary below transfers credentials, remote databases, confidence
probabilities or FDR claims between projects.

## MassFlow

- **Projects are separate.** MSMCP's core mzML/MGF readers are owned by MSMCP
  (`msmcp.mzml`, `msmcp.mgf`). The optional `imaging` extra uses the published
  lowercase `massflow` imaging package for imzML only. The analytical MassFlow
  engine is a different project (`MassFlow` import, `massflow-msms` distribution
  candidate), not a runtime or test dependency of MSMCP.
- **Reader boundary (issues #10 / #3).** The 2026-12-17 compatibility probe and
  benchmark are recorded in [`massflow-interop.md`](massflow-interop.md). The
  analytical MassFlow main `cd1bbc8` still drops MS1, omits acquisition context,
  leaves retention metadata unnormalised and lacks MSMCP's security boundary, so
  it is not a drop-in canonical reader. MSMCP retains its readers, records the
  actual `backend` in provenance, and enforces `MSMCP_MAX_IMZML_PIXELS` before
  yielding imaging spectra. The historical contract probe remains in
  [`interop-contract.md`](interop-contract.md).
- **Scoring boundary.** MSMCP's classical scorer and MassFlow's matchms-backed
  cosine engine implement different greedy matching rules; their score and
  ranking differences are documented in [`../VALIDATION_SIMILARITY.md`](../VALIDATION_SIMILARITY.md).
  MSMCP does not substitute MassFlow's scorer or equate scores. Passing data
  between the projects would require an explicit versioned exchange schema with
  units, missingness, conversion history and reader/scorer identity.

## ChromaMCP

- **Status checked:** `janusson/ChromaMCP` `main` at
  `9cdf6afabd0dfbf25aba25025da3aa7cbe900c1d` is specification-only; it has no
  implementation yet.
- **Intended scope.** ChromaMCP is intended for chromatographic domain tools
  grounded in named regulatory/standard clauses (USP `<621>`, USP `<1058>`,
  ICH Q2(R2), ICH Q14). MSMCP is a mass-spectrometry computation server: it
  extracts measured TIC/BPC/XIC traces, reports descriptive QC and acquisition
  evidence, and can compare declared mass/RT evidence.
- **Boundary.** MSMCP does not interpret method suitability, regulatory clauses,
  analytical procedure validation or fitness for a regulated decision, and
  ChromaMCP has no code or dependency relation with MSMCP today. Any future
  exchange should pass explicit trace arrays or structured evidence with units,
  source digests and limitations; MSMCP results must not be presented as
  regulatory compliance verdicts. No shared code or schema is claimed.

## MassPilot

- **Status checked:** `janusson/MassPilot` `main` at
  `e9e3fecbee9e6e9b1cc6ec9e8c422e222d881e3c` is a prototype (`v0.0.1`).
- **Existing downstream boundary.** MassPilot's `review` workflow contains a
  local stdio client for MSMCP `extract_chromatograms` schema `1.0`
  (`src/masspilot/review_workflow.py`). It checks source path, byte count,
  SHA-256 digest, request settings, array lengths, completeness and server
  provenance before preserving traces, and marks missing or mismatched traces
  unavailable. Its pinned qualification used MSMCP PR #63 (merged; current
  schema remains compatible). This is software integration coverage, not
  independent scientific validation of experimental data.
- **Other responsibilities stay downstream.** MassPilot's chemistry and
  pairwise scoring use the analytical MassFlow backend; its precursor-evidence
  workbench and report decisions are MassPilot's own. MassPilot does not
  currently consume MSMCP `search_library`, `generate_qc_summary` or
  `assess_acquisition_comparability` end to end, and MSMCP does not import
  MassPilot or claim that it does.
- **Reusable primitives.** MassPilot may import `msmcp.comparability` or
  `msmcp.background_evidence` directly, or call the MCP tools, without importing
  the server. Explicit anchors, residuals and acquisition profiles remain the
  caller's responsibility; [`issue18-comparability-slice.md`](science/issue18-comparability-slice.md)
  and [`acquisition-evidence-followup.md`](science/acquisition-evidence-followup.md)
  state the assumptions, refusal cases and limits that must travel with those
  results. There is no shared persisted calibration/case schema.

## Common boundary rules

1. Local files and stdio only; no runtime network call, hosted service or
   implicit dependency installation.
2. Inputs stay under each project's own filesystem/security policy; a future
   bridge must reapply policy to sibling files and never weaken allowed roots.
3. Preserve source identity (path, format, reader/backend, version, digest or
   explicit digest absence), units and missingness across any conversion.
4. Keep software-contract tests separate from scientific validation; no
   fingerprint is a claim of identity authenticity or analytical correctness.
5. Re-check these boundaries at pinned commits before claiming integration;
   dated qualification does not automatically qualify later revisions.
