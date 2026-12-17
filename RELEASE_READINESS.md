# MSMCP 1.1.0 release-candidate readiness

**Status: CONDITIONAL GO.** The 1.1.0 candidate passes local and hosted gates,
builds reproducibly, and passes installed-package, protocol, scientific-output
and hardened-container qualification. No critical production defect is known.
Owner approval is still required to integrate the stacked hardening PR into the
release-candidate branch, merge, tag, publish `1.1.0`, and complete official MCP
Registry registration. No merge, tag, release or registry publication was
performed.

This record covers the hardened candidate. The historical 1.0.2 record is
preserved at
[`docs/release-qualification/RELEASE_READINESS_1.0.2.md`](docs/release-qualification/RELEASE_READINESS_1.0.2.md);
the pre-hardening PR #143 evidence is preserved at
[`docs/release-qualification/installed-1.1.0-candidate-2026-12-17.json`](docs/release-qualification/installed-1.1.0-candidate-2026-12-17.json).
Software verification is separate from analytical validation; see **Scientific
limitations**.

## Candidate identity

| Item | Value |
|---|---|
| Repository | `janusson/MSMCP` |
| Base | `origin/main` @ `a56ae15296e267b6a9d737bf1690663ddc7c29b5` |
| Integration candidate PR | [#143](https://github.com/janusson/MSMCP/pull/143) (draft; `feat/release-candidate-1.1.0` @ `888b68e01de69b016b29aef814e6632fc3b53256`; base `main`; mergeable `CLEAN`; hosted `gate` green) |
| Hardening pass (stacked draft PR) | [#148](https://github.com/janusson/MSMCP/pull/148) (draft; base `feat/release-candidate-1.1.0`; head branch `feat/release-hardening-1.1.0`) |
| Qualified candidate code SHA | `2c2c8a3547525e52c6559ca9758c6714ae24c0f3` |
| Release state | Not merged, not tagged, not published, no registry entry |
| Latest published release | `1.0.4` (tag `1.0.4` → `106e5ca19fdd5b8113d0cf520ba449e78888e803`, PyPI, 2026-12-17) |
| Package version | `1.1.0` (`pyproject.toml`, `uv.lock`, `CITATION.cff`, `server.json`) |
| Python requirement | `>=3.13` |
| Core dependencies | `mcp[cli]>=2.2.0`, `pydantic>=2.12.5`, `numpy>=1.26.4` (unchanged) |
| Optional extras | `imaging` (`massflow>=0.1.2,<0.2`), `chem` (RDKit), `numpress` (pinned), `ml` (Torch; DreaMS source install) |
| Advertised tools | 16 (the 15 published 1.0.4 tools plus `assess_acquisition_comparability`) |
| Installed qualification receipt | [`docs/release-qualification/installed-1.1.0-hardening-2026-12-17.json`](docs/release-qualification/installed-1.1.0-hardening-2026-12-17.json) |

The readiness document and qualification receipts live under paths excluded from
the wheel and sdist (`RELEASE_READINESS.md`, `docs/release-qualification/**`), so
they do not alter the qualified artifact contents.

## Audit finding reconciliation (published 1.0.3 audit → 1.1.0 candidate)

Each finding was reproduced against PR #143 head `888b68e` before remediation.

| Audit finding | Classification on `888b68e` | Resolution |
|---|---|---|
| Invalid arguments return `isError:false` | **Confirmed** — invalid adduct returned `REJECTED:` text, invalid formula/peaks returned `ERROR:` text, all `isError:false` | Typed errors mapped at the MCP boundary to `isError:true` + `structuredContent.error` (`INVALID_ADDUCT`, `INVALID_FORMULA`, `INVALID_SMILES`, `INVALID_PEAK`, ...); scientific negatives remain successful results |
| Generic, non-actionable validation errors | **Confirmed** — single generic sentence for all Pydantic failures | Stable `code`, `category`, sanitized `field_paths`, input-free `message`, field-specific `recovery`; raw values/paths never echoed |
| Silently accepted unknown arguments | **Confirmed** — e.g. `ping(bogus=1)` succeeded | Every tool schema advertises `additionalProperties:false`; pre-dispatch rejection with `UNKNOWN_ARGUMENT` |
| Inadequate peak-coordinate validation | **Confirmed** — wrong cardinality, negative m/z/intensity and NaN returned text errors or crashed validation; raw coordinates echoed | Schema+runtime tuple constraints: exactly two finite coordinates, `m/z > 0`, intensity `>= 0`, max 100,000 peaks per side; sanitized `INVALID_PEAK` |
| Path-confinement checks / misleading boundary classification | **Partially resolved** in 1.1.0 — containment/symlink checks worked, but ingestion classified format before the root check and errors had no stable codes | Allowed-root check precedes format classification; structured `PATH_OUT_OF_ROOT` / `FILE_INACCESSIBLE` / `FILE_TOO_LARGE` / `SPECTRUM_LIMIT_EXCEEDED`; path/symlink/traversal tests retained |
| Root execution in core Docker container | **Confirmed** — `Dockerfile` had no `USER` and used `uv run` at runtime | Non-root UID/GID `10001:10001`, non-writable `/app`, direct `/app/.venv/bin/msmcp` entrypoint, `UV_NO_SYNC=1`/`UV_NO_CACHE=1`, default allowed root `/data`; hosted hardened-container qualification passed |
| Undisclosed network access by optional model backends | **Confirmed** — README claimed no network calls; `compute_cosine`/`search_library` declared `openWorldHint:false`; DreaMS auto-downloaded weights | `compute_cosine`/`search_library` now declare `openWorldHint:true` and describe DreaMS download; `MSMCP_DREAMS_CKPT` supports pre-provisioned local checkpoints; missing/unreadable checkpoints for DreaMS/LSM-MS2 return actionable errors; core path remains offline |
| Registry/distribution metadata gaps | **Partially resolved** — manifest/marker existed on 1.0.4, but licence metadata was absent from package metadata | Added `license = "MIT"` and `license-files = ["LICENSE"]`; validated `server.json` against official schema and `/v0/validate`; verified ownership marker survives wheel/sdist packaging |

## Scientific scope decisions (owner accepted)

- **Accepted:** bounded acquisition-aware QC evidence (#17) and the calibration/
  alignment/comparability vertical slice (#18).
- **Deferred:** quantitative noise-floor estimation, isolation-purity estimation,
  broader real-calibrant/file-level comparability research.
- **Preserved unchanged:** spectral matching semantics (classical greedy
  matching; #59 matchms-compatible scoring remains an explicit owner policy
  decision, with evidence only on separate draft PR #144) and signed embedding
  score policy (#103).
- **Disabled:** unvalidated statistical significance / p-values / q-values / FDR
  in production search; the null model remains offline research only.
- **Deferred:** unavailable foundation-model weights (#9), unnecessary durable
  execution infrastructure (#6), upstream-dependent MCP Tasks (#7), analytical
  MassFlow reader migration (#10; upstream-blocked), and significance research
  (#12/#51).

## Integration and ancestry verification

- PR #143 contains all five previously open draft PRs: heads of #138, #139,
  #140, #141 and #142 are all ancestors of PR #143 head `888b68e`.
- For every file changed by each of #138–#142, the candidate tree contains zero
  removed lines relative to that PR's head (`git diff <pr-head> HEAD -- <files>`
  produced no deletions for all five). No unique qualified PR work was omitted.
- PR #148 is a stacked follow-up branch from `feat/release-candidate-1.1.0` at
  `888b68e`; it does not create a competing release candidate and changes no
  scientific scoring/evidence semantics.
- PR #144 (#59 investigation) remains separate and untouched by production
  scoring changes.
- Overlapping PRs #138–#142 should not be merged redundantly; recommended owner
  path is to merge #148 into `feat/release-candidate-1.1.0`, review/merge #143
  as the consolidated integration path, and close superseded drafts.

## Capability and validation matrix

| Capability | Implementation state | Qualification evidence | Limits |
|---|---|---|---|
| Acquisition ingestion (mzML/MGF) | Core readers; secure bounded reads; provenance records backend/digest/versions | 1707-test suite; parser robustness; existing scientific validation; MassFlow probe rerun; installed `list_spectra`/`load_spectrum` qualification | Vendor RAW refused with guidance; optional Numpress extra separate |
| Acquisition metadata (#16) | Scoped typed `InstrumentContext`, spectrum-level source/processing refs | 8 pinned OpenMS fixtures; independent XML oracle receipt `validation/issue16-acquisition-fidelity.json`; unchanged | Parser fidelity for source declarations only |
| Spectrum selection/references | Bounded TTL reference store; strict reference syntax on resolving tools; idempotent release | Core tests; installed qualification; protocol contract tests | References are process-local, not portable identifiers |
| Chromatograms | Structured schema 1.0, bounded single-pass TIC/BPC/XIC, digest, text error records | Core/chromatogram tests; installed qualification; MassPilot boundary documented | No partial traces on limit failure |
| QC and acquisition evidence (#17) | Descriptive QC + bounded acquisition-aware evidence (no numeric noise floor/SNR) | `tests/test_qc.py`, `test_acquisition_evidence.py`, `test_background_evidence.py`; deterministic receipt `validation/background-estimators-17.json` | Centroid peaks are not background ground truth; no SNR/purity claim |
| Chemical calculations | Exact mass, adducts, isotope envelopes; strict adduct/peak input validation; RDKit optional | Chemistry tests; installed qualification; isolated RDKit venv qualification (`CO` → `CH4O`) | RDKit absent in core gate; SMILES fails closed with `MISSING_DEPENDENCY` |
| Spectral comparison/scoring | Classical scorer + embedding contracts; structured `BACKEND_UNAVAILABLE`/`EMBEDDING_FAILED`; no production significance | Similarity/embedding tests; `VALIDATION_SIMILARITY.md`; #59 investigation record; scientific regression comparison (formula/adduct/report/QC unchanged apart from path normalization) | Matching-rule discrepancy quantified; signed-score policy #103; no accuracy/FDR claim |
| Local library search | MSP/NIST, MGF, read-only SQLite under `SecurityPolicy`; context gating; uncalibrated ranking; async lifecycle | Core/search/library tests; installed qualification real MSP search, exclusions, fallback modes, error recovery; `INVALID_ARGUMENT` for out-of-range index per configured limit | Exhaustive linear scan cost remains |
| Calibration/alignment/comparability (#18) | Pure deterministic primitives + read-only MCP tool | `test_comparability.py`, `test_comparability_tool.py`, independent validation receipt `validation/issue18-comparability-validation.json`; installed qualification | Synthetic anchor ground truth; no real calibrant dataset; observed ranges are not confidence intervals |
| MassFlow/imzML (#10/#3) | MSMCP keeps core readers; optional imaging `massflow`; enforced pixel ceiling | Hardening reruns: `validation/massflow-interop-2026-12-17-hardening.json` (29/29 checks), `validation/imzml-ingestion-benchmark-hardening.json` (checks passed on 1.1.0 + locked 0.1.3) | Analytical MassFlow `cd1bbc8` upstream-blocked; benchmark descriptive |
| MCP protocol/error contract | Stable `structuredContent.error` codes/categories/field paths/recovery; unknown args rejected; truthful annotations | `tests/test_protocol_contract.py`, `tests/test_tool_schemas.py`, smoke/stdio/recovery tests, eval notebook, installed qualification on wheel+sdist, release client | Public codes stable within 1.1; no private `_tool_manager` usage |
| Distribution/packaging | Version 1.1.0; MIT licence metadata; manifest/marker; hardened container | Reproducible builds; wheel/sdist metadata checks; registry schema + official validate; fresh wheel/sdist venv qualification; hosted container job | OCI publication intentionally not performed |
| Reliability/security/deployment | Bounded limits, structured errors, session recovery, escaping of file-derived text, offline core, non-root read-only container | Full gate; installed error-recovery/cancellation; path traversal/symlink tests; hardened Docker qualification (read-only root, no network, caps dropped); no new runtime dependency | Optional extras/real-world throughput not exhaustively characterised |
| Interoperability boundaries | MassFlow, ChromaMCP, MassPilot documented; error-contract implications appended | `docs/interop-boundaries.md`, `docs/massflow-interop.md`, `docs/protocol-error-contract.md` | ChromaMCP specification-only; no sibling repos modified |

## Acceptance evidence

### Local gate on hardening tree (`2c2c8a3`)

- `uv sync --extra dev --locked --offline` → successful; `uv lock --check` clean.
- `uv run ruff format --check .` → 165 files already formatted.
- `uv run ruff check .` → All checks passed.
- `uv run mypy` → Success: no issues found in 117 source files.
- `uv run basedpyright` → 0 errors, 0 warnings, 0 notes.
- `uv run pytest -q` → **1707 passed, 21 skipped, 1 deselected** (skips: RDKit
  absent in core env, optional imaging backend absent, scipy absent,
  Windows-only path semantics, plus expected eval deselection).
- `uv run pytest tests/test_eval_notebook.py -m eval -s -q` → **PASSED
  (121/122, 1 expected DreaMS skip)** including new error-contract and
  annotation checks.
- Independent validation receipts `issue16`, `issue18`, and
  `background-estimators-17` unchanged; `validation/registry_manifest.py
  --official-validate` → `schema_valid: true`, official `{"valid": true,
  "issues": []}`, schema SHA-256
  `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`.

### Hosted CI on exact candidate SHA

- Run [50176652162](https://github.com/janusson/MSMCP/actions/runs/50176652162)
  for head `2c2c8a3547525e52c6559ca9758c6714ae24c0f3`:
  - `gate` — **SUCCESS** (1m14s)
  - `container` — **SUCCESS** (21s): hardened Docker build, non-root UID check,
    non-writable `/app` check, read-only rootfs, `--network none`,
    `--cap-drop ALL`, `no-new-privileges`, raw stdio JSON-RPC initialize +
    tools/list (16 tools) + ping + `list_spectra` + `validate_precursor` +
    `load_spectrum`.
- Earlier container runs on `b832b6bd` and `63f56049` failed during script
  bring-up (batch stdin close and container mount-path bug), not the server;
  both fixes are in `2c2c8a3`.
- Docker was unavailable locally; container qualification is **passed on hosted
  CI execution**, not marked passed from inspection.
- Readiness-only docs commits after `2c2c8a3` are excluded from package
  artifacts; hosted gate/container checks were also run on the branch head.

### Reproducible artifacts and installed qualification

Built twice from the final candidate tree (`2c2c8a3`); both builds were
byte-identical:

| Artifact | SHA-256 |
|---|---|
| `msmcp-1.1.0-py3-none-any.whl` | `e35d4b421e016d3707d9804d8d563b0c25f2d01037fe42aa840433b3c24da445` |
| `msmcp-1.1.0.tar.gz` | `4de57b114045efc68f84d21dd7a171bca94fb7ff0b5138074dbaac1b000f4240` |

- Wheel metadata: `Name: msmcp`, `Version: 1.1.0`, `License-Expression: MIT`,
  `License-File: LICENSE`, bundled `LICENSE`, README `mcp-name:
  io.github.janusson/msmcp` marker present. Sdist includes `server.json`,
  `LICENSE`, `README.md` with marker, new protocol/deployment docs and
  validation receipts; excludes readiness/qualification records and machine
  paths.
- Fresh Python 3.13.18 venvs installed offline from final wheel and sdist:
  `validation/installed_mcp_qualification.py` rc=0 for **both**:
  server `1.1.0`, protocol `2025-11-25`, 16 tools, scientific formula/adduct/
  comparability/QC outputs unchanged, error-contract codes verified
  (`INVALID_FORMULA`, `INVALID_ADDUCT`, `INVALID_PEAK`, `UNKNOWN_ARGUMENT`),
  structured bounded errors, fallback modes and `session_survived_errors: true`.
- `validation/release_qualification_client.py` rc=0 on installed wheel: all 16
  tool schemas declare `additionalProperties:false`; scientific workflow,
  search/cancellation, bounded errors with expected codes
  (`PATH_OUT_OF_ROOT`, `MALFORMED_FILE`, `UNSUPPORTED_MS_LEVEL`,
  `INVALID_ARGUMENT` for the configured spectrum bound), protocol-hardening
  checks and `stdio_session_survived_errors: true`.
- Scientific regression: compared against PR #143 receipt for `formula_chemistry`,
  `adduct_chemistry`, `comparability`, normalized `qc`/search report/
  `summarise`/dispatch outputs — identical except temporary path placeholders;
  no scoring, evidence or provenance semantics changed.
- Optional extras qualification:
  - `chem` isolated venv with RDKit `2026.09.3`: `annotate_isotopes(CO,
    is_smiles=True)` resolved `CH4O` and qualification rc=0.
  - `imaging` isolated venv with locked `massflow 0.1.3`, `pyimzml 1.5.5`:
    installed qualification rc=0 and imzML benchmark passed
    (`validation/imzml-ingestion-benchmark-hardening.json`).
  - `ml`: DreaMS package/weights and LSM-MS2 weights are unavailable in this
    environment; fail-closed and pre-provisioned/missing-checkpoint behaviour is
    covered by `tests/test_embeddings.py` (offline `MSMCP_DREAMS_CKPT` loader and
    actionable missing-checkpoint errors) and `tests/test_protocol_contract.py`.
    No real foundation-model inference was qualified.
- MassFlow compatibility rerun on the hardening tree:
  `validation/massflow-interop-2026-12-17-hardening.json` — 29/29
  characterization checks passed against analytical MassFlow `cd1bbc8`.
- Startup/tool-discovery regression check on installed wheel (3 runs):
  initialize median 0.301 s, `tools/list` median 0.0023 s, 16 tools.
  Bounded synthetic 5,000-spectrum library search probe: 0.629 s, response 4,289
  bytes, child peak RSS 95,076,352 bytes (descriptive on this host; synthetic
  performance-only fixture, not identification evidence).
- External similarity validation (`make validate-similarity`): **not run**.
  `MSMCP_VALIDATION_DATA` is unset and the pinned licensed MassBank dataset is
  not present in the workspace; `matchms` is intentionally not a runtime/test
  dependency. Existing `VALIDATION_SIMILARITY.md` records remain the reference;
  the scorer was not changed.

## Backlog disposition

No issue was closed, edited or artificially resolved. Scientific scope
decisions above reflect the owner's accepted position.

| Issue | Disposition | Next owner action |
|---|---|---|
| #2 LibraryProvider MSP/MGF/SQLite | **Complete** | Review/close after merge; no FDR/p/q reported |
| #3 Benchmark whole-slide imzML | **Complete in candidate** | Review/close after merge; hardening rerun recorded |
| #6 Durable job execution | **Deferred** (optional infrastructure) | Revisit only with concrete need |
| #7 MCP Tasks dispatch | **Upstream-blocked** on `mcp` SDK dispatch | Track upstream |
| #9 LSM-MS2 real inference | **Upstream-blocked** (no public weights) | Revisit if weights published |
| #10 Replace MSMCP mzML/MGF readers with MassFlow | **Deferred / upstream-blocked**; decision recorded | Revisit if MassFlow gains MS1/acquisition context and boundary policy |
| #12 Fitted upper-tail null | **Research-dependent; deferred beyond 1.1** | Preserve significance disabled |
| #16 InstrumentContext acquisition parameters | **Complete in candidate** | Review/close after merge |
| #17 Acquisition-aware confidence | **Bounded evidence slice complete; quantitative noise-floor/isolation-purity research deferred** | Preserve bounded evidence wording |
| #18 Calibration/alignment/comparability | **Bounded vertical slice complete; broader real-calibrant research deferred** | Preserve synthetic-ground-truth limitation |
| #19 Distribution/server.json/container | **PyPI 1.0.4 published; 1.1.0 registry-ready candidate; owner registry auth pending** | Interactive `mcp-publisher login github` + publish after 1.1.0 PyPI release; do not publish OCI image |
| #51 Search-null floor design spike | **Research-dependent; deferred** | Preserve production significance withdrawal |
| #59 Greedy-matching discrepancy | **Investigation record on separate draft PR #144; production scorer unchanged** | Owner scoring-policy decision if matchms compatibility is desired |
| #103 Signed embedding score policy | **Owner scientific-policy decision; not release-blocking** | Decide policy separately; no silent transformation |

## Remaining critical production defects

None known in the qualified candidate. Non-blocking limitations are recorded
below and in `SCIENTIFIC_VALIDATION.md`.

## Scientific limitations

- **No identification accuracy or FDR claim.** Search returns uncalibrated
  similarity rankings; production reports no p-values, q-values or FDR control.
- **QC evidence is bounded support/applicability, not noise proof.** No numeric
  noise floor, SNR cutoff or isolation purity is estimated without declared and
  validated background/transmission data.
- **Acquisition context is source-declared.** Parser fidelity on declarations
  only; absent fields remain absent; vendor/undelivered settings are not
  inferred.
- **Calibration/comparability validation uses synthetic anchor ground truth plus
  real fixture layouts.** No real calibrant dataset; observed residual ranges
  are not confidence intervals; no automatic correspondence or source mutation.
- **Similarity validation is partial.** Greedy-rule discrepancies change rankings
  on a bounded MassBank slice; external similarity validation was not rerun here
  because the licensed dataset is unavailable. Optional ML embeddings require
  real weights and were not end-to-end qualified.
- **Interoperability is bounded.** Analytical MassFlow readers are not
  equivalent; ChromaMCP is specification-only; MassPilot integration is
  documented at its pinned chromatogram adapter; no sibling repository was
  changed.
- **Optional extras not all qualified end-to-end.** Core, chem (RDKit), imaging
  (imzML) qualified; ML weights unavailable; scipy absent in core gate.
- **Container qualification covers the hardened core image only.** Optional
  extras inside the container and local Docker execution were not exercised;
  qualification evidence is the hosted CI run.

## Release notes for 1.1.0 (owner approval pending)

1. **Added capability:** bounded acquisition-aware QC evidence, real-fixture
   acquisition-context validation with source/processing refs, pure
   calibration/alignment/comparability primitives and read-only
   `assess_acquisition_comparability` (16th tool), MassFlow/imzML data-access
   qualification and pixel ceiling; version `1.1.0` metadata.
2. **Security/protocol hardening:** structured MCP error contract with stable
   codes/categories/sanitized field paths/recovery; raw input/path/exception
   text not exposed; unknown arguments rejected; peak/adduct/job/reference
   constraints enforced in schema and runtime; truthful tool annotations;
   boundary-before-format path classification; hardened non-root read-only
   Docker runtime; optional ML network disclosure and offline checkpoint
   support.
3. **Distribution:** MIT licence metadata; validated MCP Registry manifest;
   ownership marker verified in wheel metadata and sdist README; reproducible
   wheel/sdist artifacts.
4. **Unchanged:** scientific scoring, search ranking, QC evidence semantics,
   provenance contracts; significance/FDR remains disabled.

## Exact publication procedure and owner actions

1. **Review and integrate.** Review PR #148 (stacked on PR #143). Recommended:
   merge #148 into `feat/release-candidate-1.1.0`, then review/merge PR #143 to
   `main` as the single consolidated release integration. Do not merge #138–#142
   redundantly; close them as superseded after #143 lands. Leave PR #144
   separate.
2. **Pre-tag verification.** On the final `main` commit confirm
   `pyproject.toml`, `uv.lock`, `CITATION.cff` and `server.json` all say `1.1.0`;
   confirm README contains `mcp-name: io.github.janusson/msmcp`; run
   `uv run --locked pytest` and `validation/registry_manifest.py --official-validate`.
3. **Tag and publish PyPI (owner action).** Create an annotated tag `1.1.0` on
   the exact verified commit and push it. The existing publish workflow
   (`.github/workflows/publish.yml`) validates tag equals packaged version, runs
   the gate, builds artifacts and uploads to PyPI via Trusted Publishing;
   approve the `pypi` environment deployment. Verify published wheel/sdist SHA-256
   against the final-tree rebuild, verify the PyPI 1.1.0 description contains the
   `mcp-name` token, and run fresh-venv stdio qualification on the published
   artifacts. Do not publish if digests differ.
4. **MCP Registry authorization (owner action).** Install/use `mcp-publisher`,
   run `mcp-publisher login github` for the interactive GitHub device-flow as
   account `janusson`, then from the tagged repository root run
   `mcp-publisher publish` (manifest `server.json`, name
   `io.github.janusson/msmcp`, version `1.1.0`, PyPI `msmcp==1.1.0`, stdio).
   Independently verify the registry entry and package ownership acceptance. Do
   not publish an OCI image (deliberately deferred; manifest advertises PyPI
   only).
5. **Website (owner action).** A local site branch in the `msmcp-site` worktree
   (`chore/sync-published-1.0.4`, commit `f168b9d`, not pushed/deployed) syncs the
   site to published 1.0.4, removes stale SNR/automatic-fallback claims, discloses
   optional DreaMS weight downloads and notes the unreleased 1.1.0 candidate;
   its `make all` gate and upstream drift check pass. Publish/deploy it through
   the site's normal review flow while 1.0.4 is the published release; update it
   to 1.1.0 only after 1.1.0 publication is verified.
6. **Post-release.** Enter feature freeze/maintenance mode as accepted; future
   changes should be justified by correctness, security, compatibility,
   demonstrated user requirements or concrete downstream integration needs.

**Recommendation: CONDITIONAL GO** for `msmcp 1.1.0` — all executable software,
protocol, security, packaging and installed-artifact checks passed on the
candidate, and remaining work is owner approval/publication, upstream/research
scope, or explicitly unavailable optional weights/datasets rather than an
unrepaired critical production defect.
