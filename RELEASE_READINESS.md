# MSMCP 1.1.0 release-candidate readiness

**Status: CONDITIONAL GO.** Autonomous engineering for the 1.1.0 candidate is
complete; the candidate passes the local and hosted gates, builds reproducibly,
and passes real stdio qualification from freshly installed wheel and sdist
environments. Owner approval is still required to merge the draft PRs, tag and
publish `1.1.0`, and complete official MCP Registry registration. No critical
production defect is known. No merge, tag, release or registry publication was
performed during this work.

This is the current readiness record. The historical 1.0.2 record is preserved
at [`docs/release-qualification/RELEASE_READINESS_1.0.2.md`](docs/release-qualification/RELEASE_READINESS_1.0.2.md).
Software verification below is separate from analytical validation; see
**Scientific limitations**.

## Candidate identity

| Item | Value |
|---|---|
| Repository | `janusson/MSMCP` |
| Base | `origin/main` @ `a56ae15296e267b6a9d737bf1690663ddc7c29b5` |
| Qualified candidate code commit | `e9c1afe16bbd8f4dfed71a43dce2f21c05724121` |
| Candidate branch / draft PR | `feat/release-candidate-1.1.0` / [#143](https://github.com/janusson/MSMCP/pull/143) (draft) |
| Package version | `1.1.0` (`pyproject.toml`, `uv.lock`, `CITATION.cff`, `server.json`) |
| Latest published release | `1.0.4` (tag `1.0.4` @ `106e5ca19fdd5b8113d0cf520ba449e78888e803`; PyPI, 2026-12-17) |
| Candidate release state | Not tagged, not published, not merged |
| Python requirement | `>=3.13` |
| Core dependencies | `mcp[cli]>=2.2.0`, `pydantic>=2.12.5`, `numpy>=1.26.4` (unchanged) |
| Optional extras | `imaging` (`massflow>=0.1.2,<0.2`), `chem`, `numpress`, `ml` |
| Advertised tools | 16 (existing 15 plus `assess_acquisition_comparability`) |
| Installed qualification receipt | [`docs/release-qualification/installed-1.1.0-candidate-2026-12-17.json`](docs/release-qualification/installed-1.1.0-candidate-2026-12-17.json) |

The readiness document and receipt are under paths excluded from the wheel and
sdist (`RELEASE_READINESS.md` and `docs/release-qualification/`), so they do not
alter the qualified package artifact contents.

## Integrated work

The candidate integrates the open reviewable draft PRs without rebuilding their
functionality; the underlying PRs remain open for owner review.

| Source | Issue | Integrated result | Scientific/applicability limit |
|---|---|---|---|
| #138 / #139 | #17 | Bounded acquisition-aware QC evidence in `generate_qc_summary`: representation-aware noise-floor applicability, centroided fragment-region observations, observed prior-MS1 isolation-window composition, source-declared isolation terms; deterministic background/diagnostic/isolation-interference primitives and validation receipt | No numeric noise floor/SNR or isolation purity is estimated without declared background/transmission data; observations are not confidence, identity or FDR |
| #140 | #16 | Real-fixture acquisition-context validation (eight pinned OpenMS fixtures, independent ElementTree oracle receipt), spectrum-level `sourceFileRef`/`dataProcessingRef`, docs acceptance reconciliation | Parser fidelity on source declarations only; `userParam`/software/data-processing lists and delivered instrument performance are not inferred |
| #141 | #18 | Pure `msmcp.comparability` calibration/alignment/comparability primitives and read-only `assess_acquisition_comparability`; known-drift synthetic validation and real-fixture context/RT checks | First bounded vertical slice; explicit anchors/residuals only, observed residual ranges are not confidence intervals, no automatic feature correspondence or real calibrant validation |
| #142 | #10, #3 | Dated MassFlow compatibility probe/handoff and decision to keep MSMCP readers; reproducible synthetic imzML benchmark, boundary-failure verification, enforced `MSMCP_MAX_IMZML_PIXELS` ceiling | #10 remains upstream-blocked (analytical MassFlow `cd1bbc8` drops MS1/acquisition context); benchmark is descriptive on one host, pixel ceiling above measured 256×256 is an engineering guard |
| Integration | various | 1.1.0 metadata/version reconciliation; README 16-tool surface; updated installed/release qualification scripts plus schema-drift regression test; `docs/interop-boundaries.md`; stale roadmap/architecture/interop/QC/distribution status reconciled | No scoring, ranking, confidence, FDR or search-contract semantics changed; no new dependency or network surface |
| #144 (separate draft) | #59 | Bounded MassBank 2026.03 greedy-matching discrepancy and ranking-impact investigation record and synthetic tests | Investigation only; production scorer unchanged; one positive ESI MS2 slice; agreement is not accuracy |

## Capability and validation matrix

| Capability | Implementation state | Evidence in this candidate | Qualification level / limitation |
|---|---|---|---|
| Acquisition ingestion (mzML/MGF) | Complete core readers; secure bounded reads; provenance records actual backend, digest, versions | Core test suite; parser-robustness/Hypothesis tests; existing independent validation in `SCIENTIFIC_VALIDATION.md`; MassFlow probe receipt | Software-verified; exact-mass/isotope and mzML ingestion previously independently validated; vendor RAW refused with guidance; Numpress optional |
| Acquisition metadata (#16) | Scoped typed `InstrumentContext` declarations carried into provenance/reports; absent fields stay absent | 8 pinned OpenMS fixtures; independent ElementTree XML oracle receipt `validation/issue16-acquisition-fidelity.json`; tool-output provenance tests | Software/parser fidelity only; raw `userParam`/software/data-processing lists, external scan dereferencing and delivered performance are outside the typed slice |
| Spectrum selection / references | `list_spectra`, `load_spectrum`, `summarise_reference`, `release_reference`, bounded TTL/TTL-eviction reference store | Core tests, stdio smoke, installed qualification | Software-verified; references are process-local, not portable identifiers |
| Chromatograms | `extract_chromatograms` schema 1.0, bounded single-pass TIC/BPC/XIC, mandatory source digest, structured output | Core/chromatogram tests; installed qualification; MassPilot downstream adapter boundary documented | Software/schema verified; no partial trace on limit failure; MassPilot integration is limited to its pinned chromatogram adapter, not analytical validation |
| QC and acquisition evidence (#17) | Descriptive QC plus bounded acquisition-aware evidence section and reusable primitives | `tests/test_acquisition_evidence.py`, `tests/test_background_evidence.py`, `tests/test_qc.py`; deterministic receipt `validation/background-estimators-17.json`; pinned experimental fixtures | Software/arithmetic verified on synthetic and real-format fixtures; no numeric noise-floor/SNR or isolation-purity claim; centroid peaks are not background ground truth |
| Chemical calculations | Exact mass, adduct offsets, isotope envelopes, precursor gate; optional RDKit SMILES and optional ML embedders fail closed when absent | `tests/test_chem.py`; installed qualification checks formula/adduct chemistry and fail-closed SMILES | Core formula/adduct behavior backed by independent chemistry tests and prior independent validation; RDKit/scipy not installed in this candidate's core gate (skips recorded below) |
| Spectral comparison / scoring | Classical scorer and embedding contracts; finite `[0,1]` range check; no production significance | `tests/test_scoring.py`, similarity/embedding tests; `VALIDATION_SIMILARITY.md`; #144 investigation record | Partial independent comparison; greedy-matching difference is quantified but production semantics unchanged; signed embedding score policy is issue #103; no identification accuracy or FDR claim |
| Local library search | MSP/NIST, MGF and read-only SQLite providers under `SecurityPolicy`; context gating; uncalibrated ranking; async job lifecycle | Core/search/library-format tests; installed qualification (real MSP read, precursor/polarity exclusions, malformed/MS1/outside-root errors, fallback modes) | Software/contract verified; production search reports no p/q-values or FDR filter; exhaustive linear scan cost remains |
| Calibration, alignment and comparability (#18) | Pure deterministic primitives plus bounded read-only MCP tool | `tests/test_comparability.py`, `tests/test_comparability_tool.py`; `validation/issue18-comparability-validation.json` (known injected drift, held-out validation, refusal cases, real RT-layout/context checks) | Software/arithmetic verified; mass/RT anchor ground truth is synthetic; no independent real calibrant dataset; observed residual ranges are not statistical confidence intervals |
| MassFlow / imzML data access (#10/#3) | MSMCP keeps mzML/MGF and optional lowercase imaging `massflow` for imzML; enforced pixel ceiling | `validation/massflow-interop-2026-12-17.json`, `validation/imzml-ingestion-benchmark.json`, `docs/massflow-interop.md`, boundary tests; `validation/massflow_compat_probe.py` tests | Software/interoperability characterization only; analytical MassFlow not a production candidate; optional imaging extra absent from this core gate; benchmark numbers descriptive |
| Distribution / installed package | Version 1.1.0 metadata; reproducible wheel/sdist; 16-tool stdio qualification; registry manifest tests and offline install docs | Two identical builds (digests below); fresh wheel and sdist venv qualification; `release_qualification_client.py`; `tests/test_distribution.py` | Core wheel/sdist qualified; optional extras and container publication not re-qualified/not published; registry publication awaits owner auth |
| Reliability, security, protocol | Bounded limits, structured errors with session recovery, cancellation, escaping of untrusted report text, offline stdio | Lint/type/test/eval gates; installed error-recovery checks; installed cancellation qualification; security/parser tests; no new runtime dependency | Passing software gates do not by themselves certify analytical validity; optional extras/real-world throughput not exhaustively characterized |
| Interoperability boundaries | Documented with MassFlow, ChromaMCP and MassPilot | `docs/interop-boundaries.md`, `docs/massflow-interop.md`, `docs/interop-contract.md` | ChromaMCP is specification-only; MassPilot integration is limited to its pinned local MS2 chromatogram extraction adapter; no claim of full MassPilot adoption |

## Acceptance evidence

### Local gate (run in isolated worktree at candidate code commit `e9c1afe`)

- `uv sync --extra dev --locked --offline` -> successful; `msmcp 1.1.0` editable install.
- `uv run ruff format --check .` -> `159 files already formatted`.
- `uv run ruff check .` -> `All checks passed!`.
- `uv run mypy` -> `Success: no issues found in 114 source files`.
- `uv run basedpyright` -> `0 errors, 0 warnings, 0 notes`.
- `uv run pytest -q` -> **1679 passed, 21 skipped, 1 deselected** (16.91 s).
  Skips: RDKit absent (1), optional imaging backend absent (18 test cases/parametrizations), scipy absent (1), Windows-only path semantics (1), plus expected deselection of eval marker. No failures.
- `uv run pytest tests/test_eval_notebook.py -m eval -s -q` -> **121/122 passed**, 1 expected DreaMS optional-model skip, **verdict PASSED**; includes `assess_acquisition_comparability` case and 16-tool list check.
- Independent validation receipts reproduced exactly:
  - `validation/issue16_acquisition_fidelity.py --output <tmp>` -> JSON equal to `validation/issue16-acquisition-fidelity.json`.
  - `validation/issue18_comparability_validation.py --output <tmp>` -> JSON equal to `validation/issue18-comparability-validation.json`.
  - `validation/background_estimators_17.py --output <tmp>` -> JSON equal to `validation/background-estimators-17.json`.

### Hosted CI

- `gate` check **SUCCESS** on exact candidate code SHA `e9c1afe16bbd8f4dfed71a43dce2f21c05724121`:
  pull-request run [50168744075](https://github.com/janusson/MSMCP/actions/runs/50168744075),
  job `154710816901`, duration 1m0s. The workflow runs the same format, lint,
  mypy, basedpyright, fast tests and eval notebook commands as above.
- The subsequent readiness-only commit `39661c6596ba59754c6e6df8d9e19066689b5e71`
  on the same branch also passed the hosted `gate` (run
  [50169246202](https://github.com/janusson/MSMCP/actions/runs/50169246202),
  1m1s); its only paths (`RELEASE_READINESS.md`, `docs/release-qualification/`)
  are excluded from the wheel/sdist, and rebuilding from that commit reproduced
  the identical artifact digests above. Later readiness-only edits on the same
  documented scope do not change packaged contents.
- PR: <https://github.com/janusson/MSMCP/pull/143> (draft; not merged).

### Readiness-candidate build and installed-package qualification

Built from commit `e9c1afe` with `uv build` twice; both builds produced
byte-identical artifacts:

| Artifact | SHA-256 |
|---|---|
| `msmcp-1.1.0-py3-none-any.whl` | `c46fc1303d9a83f94ec90117247cdd07c8af1979014a819219c3d13ffc790b61` |
| `msmcp-1.1.0.tar.gz` | `81f07023f508e1f403f0071b26f0b0f575259306a66f2164a189077b5d34987e` |

Wheel contents include the new `msmcp/comparability.py`, `tools/comparability.py`,
`acquisition_evidence.py`, `background_evidence.py` and `py.typed`; sdist
includes `server.json`, `docs/interop-boundaries.md` and the new validation
files. No machine paths appear in the recorded receipt.

Fresh Python 3.13.18 venvs installed from the wheel and from the sdist (resolved
`mcp 2.3.0`, `numpy 2.5.5`, `pydantic 2.14.4`; no editable link/source
checkout import path):

- `validation/installed_mcp_qualification.py --server-command <venv>/bin/msmcp`
  passed for **both** wheel and sdist: server metadata `1.1.0`, protocol
  `2025-11-25`, all **16** expected tools, operational `ping`, formula/adduct
  chemistry and fail-closed SMILES, `assess_acquisition_comparability` returning
  `schema_version="1.0"` and `comparable_within_declared_criteria`, QC evidence
  output, real MSP library search with precursor/polarity exclusions and
  provenance digest, all fallback modes, structured errors for outside-root /
  malformed library / MS1 / spectrum bound, and `session_survived_errors: true`.
- `validation/release_qualification_client.py --server-command <wheel-venv>/bin/msmcp`
  passed: 16-tool schema check, all core tools exercised, async search,
  cancellation, bounded errors and `stdio_session_survived_errors: true`.
- Evidence: [`docs/release-qualification/installed-1.1.0-candidate-2026-12-17.json`](docs/release-qualification/installed-1.1.0-candidate-2026-12-17.json).

`make validate-similarity` was not run (opt-in, requires external MassBank
dataset via `MSMCP_VALIDATION_DATA`; existing validation records remain the
reference and the scorer is unchanged). The MassFlow compatibility probe and
imzML benchmark were not rerun in this candidate pass; their recorded evidence
is from the integrated PR #142 at base `a56ae15`, with no code change on
integration except README/docs/metadata. Optional `[chem]`, `[imaging]`, `[ml]`
extras were not installed in the candidate gate; core behavior was verified and
optional paths remain fail-closed when absent.

## Backlog disposition (all open issues evaluated on 2026-12-17)

No issue was closed, edited or artificially resolved; owner review follows the
draft PRs.

| Issue | Disposition | Evidence / next owner action |
|---|---|---|
| #2 LibraryProvider MSP/MGF/SQLite | **Complete** (recommend close after owner review) | Acceptance criteria met and shipped in 1.0.2–1.0.4; documented SQLite schema, parity tests and provenance. The old "fitted null must land" sequencing clause is superseded by the 1.0.2 significance withdrawal (#72); no FDR/p/q is reported. |
| #3 Benchmark whole-slide imzML | **Complete in candidate; recommend close after merge** | Reproducible benchmark receipt, measured memory/time, enforced pixel ceiling, boundary failures in PR #142. |
| #6 Durable job execution | **Optional / deferred** | In-process executor with TTL and cancellation is working; durable implementation is an extension behind `JobExecutor`, not required for v1.1. |
| #7 MCP Tasks dispatch | **Upstream-blocked** | Depends on installed `mcp` SDK dispatching `tasks/*`; local polling semantics remain documented. |
| #9 LSM-MS2 real inference | **Upstream-blocked** | No public inference weights; bring-your-own-checkpoint adapter fails closed. |
| #10 Replace MSMCP mzML/MGF readers with MassFlow | **Upstream-blocked / decision recorded** | Analytical MassFlow `cd1bbc8` still drops MS1, omits acquisition context, lacks security boundary; MSMCP readers retained with provenance; upstream acceptance handoff in `docs/massflow-interop.md`. |
| #12 Fitted upper-tail null | **Research-dependent / deferred beyond v1.1** | Not validated on held-out decoy data; production significance withdrawn; null model offline-research only. |
| #16 InstrumentContext acquisition parameters | **Complete in candidate; recommend close after merge** | Eight pinned real-format fixtures, independent XML oracle receipt, provenance projection and additive source/processing refs in PR #140; acceptance reconciliation in `docs/acquisition-context.md`. |
| #17 Acquisition-aware confidence | **Bounded evidence slice complete; remaining quantitative claims research-dependent** | PR #138/#139 delivered primitives, explicit applicability/refusals, validation receipt and QC evidence. Numeric noise floor/isolation purity requires declared background/transmission model and independent validation; no confidence/FDR claim. |
| #18 Calibration/alignment/comparability | **Bounded vertical slice complete; broader scope optional/future** | PR #141 meets the issue's acceptance criteria for explicit anchors/residuals/profiles and refusal cases; file-level extraction, automatic correspondence, real calibrants and more alignment families remain future work. |
| #19 Distribution/server.json/container | **Owner-blocked (registry auth); PyPI publication done** | 1.0.4 published with artifacts verified and ownership token; official registry interactive `mcp-publisher login github` / publish remains owner action; OCI publication deliberately deferred; 1.1.0 candidate metadata prepared. |
| #51 Search-null floor design spike | **Research-dependent / deferred** | Blocked on held-out realistic decoy data and prespecified evaluation; production significance remains withdrawn. |
| #59 Greedy-matching discrepancy | **Research investigation completed (separate draft PR #144)** | Bounded MassBank 2026.03 record and recommendation; production scorer unchanged; adopting matchms-compatible matching is an explicit owner scoring-policy change. |
| #103 Signed embedding score policy | **Owner scientific-policy decision; not release-blocking** | Fail-closed `[0,1]` contract documented; alternatives (clamp/shift/signed contract/non-negative backend) require owner decision and tests before changing `msmcp.search.similarity.v1`; no silent transformation. |

## Scientific limitations

- **No analytical identification or false-discovery claim.** Search returns
  uncalibrated similarity rankings; no production p-values, q-values or FDR
  control. `msmcp.models.null_model` is offline research only.
- **QC evidence is bounded support/applicability, not noise proof.** Centroid
  arrays are retained features, not a noise-only population. No numeric noise
  floor, SNR cutoff or isolation purity is estimated without declared,
  validated background/transmission data.
- **Acquisition context is source-declared.** Parsed declarations establish
  parser fidelity only; absent fields remain absent, vendor/undelivered settings
  are not inferred, and library entries without unified activation metadata stay
  unknown.
- **Calibration/comparability validation is synthetic ground truth plus real
  fixture layouts.** No independent real calibrant anchor dataset is in the
  repository; observed residual ranges are not confidence intervals and no
  automatic correspondence or source mutation exists.
- **Similarity validation is partial.** Greedy-rule discrepancies change
  rankings on a bounded MassBank slice; agreement is not accuracy. Optional
  foundation-model embeddings require real weights and fail closed without them.
- **Interoperability is bounded.** MassFlow analytical readers are not
  equivalent; ChromaMCP is specification-only; MassPilot integration is limited
  to its pinned MS2 chromatogram adapter. No full cross-project validation is
  claimed.
- **Optional extras not re-qualified here.** RDKit, imaging MassFlow and scipy
  paths were skipped in this core environment; their prior qualification records
  and fail-closed contracts remain, and must be re-run when those extras change.

## Owner actions and release recommendation

1. Review and approve/merge the underlying draft PRs (#138–#142) or the
   integration draft PR #143 (which contains them plus readiness reconciliation
   and version 1.1.0 metadata). Do not merge without the owner's normal review.
2. Decide and authorize the `1.1.0` tag and PyPI publish workflow; tag must match
   packaged version `1.1.0`.
3. After publication, verify the published artifacts and PyPI description contain
   the `mcp-name: io.github.janusson/msmcp` token, then complete the interactive
   `mcp-publisher login github` + `publish server.json` flow for issue #19 and
   independently verify the registry entry.
4. Decide the remaining scientific policy/research questions: #103 signed
   embedding score policy, #59 matchms-compatible scoring policy (separate
   draft PR #144 is evidence only), #17 quantitative noise/purity validation,
   #18 broader file-level/real-calibrant scope, and #12/#51 significance work.
5. Freeze features after acceptance; future changes should be limited to
   correctness, security, compatibility and demonstrated user needs.

**Recommendation: CONDITIONAL GO** for `msmcp 1.1.0` — all local/hosted software
gates and installed-package qualifications passed on the candidate, and the
remaining items are owner approvals, external/upstream dependencies, or
research/optional scope rather than unrepaired critical production defects.
