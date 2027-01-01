# Post-release engineering and scientific research programme — owner decisions

Date: 2026-12-18. Protected production baseline: MSMCP `1.1.0`, release
commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`; programme baseline
`origin/main` `ef7efd1952cda40be3345bb36221ffdc46c4992f`. No experimental
work is merged into `main`, no package/tag/registry publication occurred, and
production scoring/significance/default contracts are unchanged.

**Status update (reconciled 2027-01-01).** The owner-approved workstreams #2
(cached + optional strict library validation) and #103 (raw signed embedding
contract) and the disposition/evidence records were consolidated and merged to
`main` for the `1.2.0` candidate (PR #159 at `f4a9c3b`, followed by #160,
#161, #162 and #164 at `dc91e64`). `1.2.0` publication was withheld; the
corrective release `1.2.1`, which also fixes embedding cosine endpoint
round-off, is merged on `main` through verified baseline `34fa38e` (PR #166
`c85962c`, PR #165 `af0f2b0`, PR #169 `34fa38e`; hosted CI run `53034324785`
passed `gate` and `container` on that baseline), followed by a docs-only
reconciliation commit that must pass hosted CI on final `main` before tagging.
It is NOT yet tagged or published (see
[`release-1.2.1-candidate.md`](release-1.2.1-candidate.md)). PyPI and GitHub
Releases remain at `1.1.0` and the public MCP Registry entry remains absent.
The experimental branches and draft PRs remain preserved; the published `1.1.0`
baseline is unchanged. Statements below that describe #154/#157 as draft
reflect the 2026-12-18 programme state before consolidation.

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
| **#2** LibraryProvider validation | Owner selected cached receipt + optional strict preflight. PR #154 now integrates cached/strict modes, MSMCP_LIBRARY_VALIDATION_MODE/CACHE, honest status/provenance, typed strict failure and post-scan TOCTOU recheck; benchmark unchanged. | **GO FOR INDEPENDENT REVIEW** | Draft integration review; literal strict mode supplies whole-library pre-dispatch criterion; cached misses remain explicit first-record probes. |
| **#10** MassFlow reader parity | Confirmed MassFlow `origin/main` `052ec45` still drops non-MS2 spectra and lacks lossless acquisition/context/provenance/security semantics. Upstream additive raw-reader API and downstream fallback packages documented. | **DEFER — UPSTREAM BLOCKER** | Coordinate new additive raw-reader contract upstream; keep MSMCP readers and existing compatibility check. |
| **#59** Greedy matching | Owner decided to maintain current production scoring and defer product-priority greedy/maximum-weight assignment to a future versioned scoring revision. Decision record updated; no scoring change. | **DEFER — FUTURE VERSIONED SCORING REVISION** | No action now; future revision requires independent accuracy/false-match validation and re-qualification. |
| **#103** Signed embedding scores | Owner adopted raw signed embedding contract `[-1, 1]` (`msmcp.search.similarity.embedding.signed.v1`); classical stays `[0, 1]`. PR #157 implements candidate validation, report/provenance disclosure, docs and regression tests; clamping/non-negative rectification rejected. | **CONDITIONAL GO — OWNER POLICY ADOPTED; DRAFT REVIEW** | Review draft integration into main; no merge/publication in this branch. |
| **#17** Acquisition-aware confidence | Owner approved independent dataset acquisition and prespecified protocol. Evidence gap remains until licensed blank/profile/replicate/transmission data are acquired. | **RESEARCH ONLY** | Execute prespecified protocol `independent-dataset-validation-protocol-17-12-51.md` when datasets are obtained; no numeric claim before held-out validation. |
| **#12, #51** Null-model research | Negative held-out result critically assessed; owner approved independent entrapment/known-absent dataset acquisition and prespecified protocol. No model adopted; production significance disabled. | **RESEARCH ONLY** | Execute entrapment/held-out protocol when licensed independent data exist; negative results remain acceptable. |
| **#7** MCP Tasks | Re-ran readiness on installed `mcp 2.3.0` (also current PyPI): no `tasks/*` dispatch, no bundled Python Tasks extension package. | **DEFER — UPSTREAM BLOCKER** | Recheck on SDK upgrade; do not implement a private Tasks protocol. |
| **#9** LSM-MS2 | Official upstream check (2026-12-18): 24 files, research code only, zero releases, no weights/checkpoints, no license. | **DEFER — UPSTREAM BLOCKER** | Revisit only on licensed authoritative weights/interface; keep fail-closed checkpoint path. |
| **#19** Distribution | Owner acknowledged/holds for owner interactive `mcp-publisher login github` and verification; confirmed no OCI publication needed currently. Verified 1.1.0 artifacts/server.json/owner sequence remain recorded; public Registry lookup remains `count: 0` (verified 2027-01-01). `1.2.1` source is verified through baseline `main` `34fa38e` (with a docs-only follow-up requiring final hosted CI) but not yet tagged/published. | **CONDITIONAL GO / HOLD FOR OWNER** (OCI: **REJECT — INSUFFICIENT MERIT** currently) | After owner-approved PyPI `1.2.1` publication, run interactive login + publish/verify per `docs/registry-publication-1.2.1.md`, then close #19. No OCI publication. |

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

## Owner decisions received (2026-12-18) and follow-through

1. **#2 — proceed with cached receipt + optional strict preflight.** PR #154
   now contains the candidate integration: cached content-bound receipts default,
   `MSMCP_LIBRARY_VALIDATION_MODE=strict` optional full preflight, honest
   provenance/dispatch validation status, typed late-record failure in strict
   mode and post-scan TOCTOU recheck. Integrated on `main` for the unreleased
   `1.2.0` candidate (PR #159 at `f4a9c3b`); carried by the verified `1.2.1`
   source through baseline `main` `34fa38e` (docs-only follow-up pending final
   CI; not yet tagged/published); `1.2.0` withheld and not published.
2. **#59 — maintain current production scoring; defer product-priority greedy
   and maximum-weight assignment to a future versioned scoring revision.** PR
   #156 decision record updated; no production scoring change.
3. **#103 — adopt raw signed embedding contract `[-1, 1]`.** PR #157 now
   contains the candidate implementation for embedding methods under
   `msmcp.search.similarity.embedding.signed.v1`; classical keeps
   `msmcp.search.similarity.v1` in `[0, 1]`. Report/provenance disclosure,
   validation boundaries and regression tests updated; integrated on `main`
   for the `1.2.0` candidate (PR #159); the endpoint round-off correction is
   merged into verified `1.2.1` source through baseline `main` `34fa38e` (PR
   #166 `c85962c`) and remains unpublished pending final-commit CI and owner
   approval; `1.2.0` withheld and not published.
4. **#17 / #12 / #51 — approve acquisition of independent blank/profile/
   entrapment datasets and prespecified validation protocols.** Prespecified
   protocol and dataset manifest requirements added in
   `docs/science/independent-dataset-validation-protocol-17-12-51.md`; no
   dataset committed/downloaded and production science unchanged.
5. **#19 — hold for owner interactive login/publication; confirm no OCI needed
   currently.** Registry handoff remains owner-side; OCI publication is not
   planned.
6. **#7 / #9 / #10 — wait for upstream native Tasks dispatch, licensed LSM-MS2
   weights and additive MassFlow raw-reader API.** No further MSMCP action;
   readiness/compatibility checks remain available.
