# Post-release engineering and scientific research programme — owner decisions

Date: 2026-12-18. Protected production baseline: MSMCP `1.1.0`, release
commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`; programme baseline
`origin/main` `ef7efd1952cda40be3345bb36221ffdc46c4992f`. No experimental
work is merged into `main`, no package/tag/registry publication occurred, and
production scoring/significance/default contracts are unchanged.

## Workstream branches and review packages

| Workstream | Issue(s) | Branch / draft PR | Evidence |
|---|---|---|---|
| A — LibraryProvider validation | #2 | `experiment/library-validation-a` / draft PR #154 | `docs/science/library-validation-receipts-2.md`, `src/msmcp/library_validation.py`, tests, synthetic 1k/10k/100k benchmark JSON |
| B — MassFlow reader parity | #10 | `experiment/massflow-reader-parity-b` / draft PR #155 | `docs/massflow-reader-parity-10.md` (upstream/downstream packages) |
| C — Greedy matching policy | #59 | `experiment/matching-policy-c` / draft PR #156 | `docs/science/matching-policy-decision-59.md` |
| D — Signed embedding similarity | #103 | `experiment/signed-similarity-contracts-d` / draft PR #157 | `validation/similarity_contracts_103.py`, tests, `docs/science/similarity-contracts-103.md` |
| E — Acquisition-aware confidence | #17 | this branch (`experiment/research-dispositions-efghi`) | `docs/science/acquisition-confidence-evidence-gap-17.md` |
| F — Null-model research | #12, #51 | this branch | `docs/science/null-model-negative-result-assessment-12-51.md` |
| G — MCP Tasks | #7 | this branch | `validation/mcp-tasks-readiness-2026-12-18.json`, `docs/science/mcp-tasks-readiness-7.md` |
| H — LSM-MS2 | #9 | this branch | `docs/science/lsm-ms2-upstream-check-9.md` |
| I — Distribution | #19 | this branch | `docs/distribution-owner-handoff-19.md` |

## Issue-by-issue disposition and classification

| Issue | Outcome | Classification | Owner decision / next action |
|---|---|---|---|
| **#2** LibraryProvider validation | All shipped except literal whole-library pre-dispatch criterion. Prototype content-bound receipts, strict/cached/deferred modes, cache invalidation, symlink/corruption/mutation/TOCTOU handling and 100k synthetic benchmark completed. Warm cached lookup 4.4 ms vs 1.59 s cold on synthetic minimal 100k MSP; real records cost more. | **GO FOR INDEPENDENT REVIEW** | Decide whether to adopt optional cached/strict receipt architecture or keep immediate dispatch with explicit job-state validation. Do not treat first-record probe as whole-library validation. |
| **#10** MassFlow reader parity | Confirmed MassFlow `origin/main` `052ec45` still drops non-MS2 spectra and lacks lossless acquisition/context/provenance/security semantics. Upstream additive raw-reader API and downstream fallback packages documented. | **DEFER — UPSTREAM BLOCKER** | Coordinate new additive raw-reader contract upstream; keep MSMCP readers and existing compatibility check. |
| **#59** Greedy matching | Approved decision record based on existing pinned MassBank and adversarial evidence: current query-order nearest is order-dependent/asymmetric; product greedy and optimal agree on 99.90 % of pairs/100 % top-k here; greedy and optimal diverge on crafted cases and cost. No production scoring change. | **GO FOR INDEPENDENT REVIEW** | If a future scoring revision is desired, choose product-priority greedy (with versioned contract/re-qualification) or maximum-weight assignment; require independent accuracy/false-match evaluation. |
| **#103** Signed embedding scores | Versioned contract prototype covers current `[0,1]`, raw signed `[-1,1]`, affine `(c+1)/2`, diagnostic clamp, and non-probabilistic presentation labels; tests verify boundaries/fail-closed/order/ties. Existing real DreaMS measurement remains the evidence base. | **GO FOR INDEPENDENT REVIEW** | Choose signed raw embedding contract (preferred) or disclosed affine if `[0,1]` mandatory; reject clamping/non-negative rectification. No default change until approved. |
| **#17** Acquisition-aware confidence | Existing bounded evidence is correctly limited; committed OpenMS fixtures lack raw/profile blanks, noise-only ground truth, controlled CE series and transmission/purity references. No physical model can be defensibly estimated from available data. | **RESEARCH ONLY** | Obtain licensed blank/profile/replicate/transmission data and prespecify validation before any numeric noise/SNR/purity/confidence claim. |
| **#12, #51** Null-model research | Negative held-out result critically assessed: exchangeability fails (precursor-matched target/decoy ratio 3.79× at 0.5), fitted GPD/Beta/tail-fraction variants are anti-conservative, empirical FDR not controlled, floors dominate at 100k. No model adopted. | **RESEARCH ONLY** | Use independent entrapment/known-absent or context-matched held-out data and prespecified calibration; keep significance/FDR disabled. |
| **#7** MCP Tasks | Re-ran readiness on installed `mcp 2.3.0` (also current PyPI): no `tasks/*` dispatch, no bundled Python Tasks extension package. | **DEFER — UPSTREAM BLOCKER** | Recheck on SDK upgrade; do not implement a private Tasks protocol. |
| **#9** LSM-MS2 | Official upstream check (2026-12-18): 24 files, research code only, zero releases, no weights/checkpoints, no license. | **DEFER — UPSTREAM BLOCKER** | Revisit only on licensed authoritative weights/interface; keep fail-closed checkpoint path. |
| **#19** Distribution | Verified 1.1.0 published artifacts, server.json validation (official endpoint HTTP 200 valid), registry still absent (`count: 0`), shortest owner interactive publication sequence and OCI burden assessment recorded. | **CONDITIONAL GO** (OCI: **REJECT — INSUFFICIENT MERIT** currently) | Owner runs `mcp-publisher login github` + publish/verify per `docs/registry-publication-1.1.0.md`, then closes #19. No OCI publication now. |

## Verification summary

- Branch A: ruff/format/mypy/basedpyright pass; full suite **1773 passed, 21
  skipped, 1 deselected**; benchmark receipt generated.
- Branch B: docs-only; `tests/test_no_machine_paths.py` **12 passed**.
- Branch C: docs-only; `tests/test_matching_discrepancy_59.py` +
  `tests/test_scorer_parity.py` **50 passed**; no-machine-paths **12 passed**.
- Branch D: ruff/mypy/basedpyright pass; full suite **1771 passed, 21 skipped,
  1 deselected**.
- Research branch E–I: targeted null/tasks/machine-path tests **41 passed**;
  full suite **1762 passed, 21 skipped, 1 deselected**.
- No production artifact, tag, branch deletion, issue closure, merge or
  publication was performed.

## Consolidated owner decisions requested

1. **#2 architecture:** choose cached content-bound receipts + optional strict
   preflight, asynchronous job-state validation, or keep current behavior and
   document the gap. Full synchronous validation is the literal criterion but
   changes dispatch latency to O(library).
2. **#59 scoring policy:** decide whether to pursue product-priority greedy or
   maximum-weight assignment in a future versioned scoring revision; require
   independent accuracy/false-match validation first.
3. **#103 similarity policy:** select signed raw embedding contract or explicit
   affine `[0,1]` transformation, and approve contract/version/disclosure work.
4. **#17 / #12 / #51 research direction:** approve acquisition of independent
   raw/blank/entrapment datasets and a prespecified validation protocol; no
   feature change until then.
5. **#19 registry:** owner publishes the already-validated 1.1.0 manifest via
   interactive device flow and verifies the entry; decide later only if a
   concrete OCI deployment need appears.
6. **Upstream #10 / #7 / #9:** no MSMCP action until upstream provides the
   documented raw-reader contract, native Tasks dispatch/package, or licensed
   LSM-MS2 weights.
