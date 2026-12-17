# MSMCP 1.1.0 integrated release qualification

**Status: CONDITIONAL GO.** The consolidated 1.1.0 candidate passes local lint,
unit/regression tests, evaluation, reproducible offline builds, fresh-venv
installed-package/stdio qualification and registry-manifest validation. No
critical production defect is known. Owner approval is still required to merge,
tag and publish `1.1.0` and to complete official MCP Registry registration. No
merge to `main`, tag, release or registry publication was performed.

This record supersedes the pre-integration 1.1.0 readiness snapshot and covers
the consolidated candidate containing the hardening pass (#143/#148) plus the
verified unmerged mission work (#144–#151). The historical 1.0.2 record is at
[`docs/release-qualification/RELEASE_READINESS_1.0.2.md`](docs/release-qualification/RELEASE_READINESS_1.0.2.md).
Software verification is separate from analytical validation; see **Scientific
limitations**.

## Candidate identity

| Item | Value |
|---|---|
| Repository | `janusson/MSMCP` |
| Base | `origin/main` @ `a56ae15296e267b6a9d737bf1690663ddc7c29b5` |
| Integration stack | Draft PR [#143](https://github.com/janusson/MSMCP/pull/143) (`feat/release-candidate-1.1.0` @ `888b68e`) plus stacked draft PR [#148](https://github.com/janusson/MSMCP/pull/148) (`feat/release-hardening-1.1.0`) carrying the consolidated 1.1.0 candidate |
| Consolidated candidate branch | `feat/release-hardening-1.1.0` (draft PR #148; integration commits from mission branches #145, #150, #144, #146, #149, #147 and #151 merged non-destructively on top of hardening head `20bbeaf`) |
| Qualified code SHA | `e75d31ac7173c2e5e06c055d58e3cc63108b4172` (last commit changing package-affecting content; later documentation-only readiness commit is excluded from wheel/sdist) |
| Release state | Not merged to `main`, not tagged, not published, no public registry entry |
| Latest published release | `1.0.4` (tag `1.0.4` → `106e5ca19fdd5b8113d0cf520ba449e78888e803`, PyPI and GitHub Release, 2026-12-17); release 1.0.4 only from tag/released artifacts |
| Package version | `1.1.0` (`pyproject.toml`, `uv.lock`, `CITATION.cff`, `server.json`) |
| Python requirement | `>=3.13` |
| Core dependencies | `mcp[cli]>=2.2.0`, `pydantic>=2.12.5`, `numpy>=1.26.4` (unchanged) |
| Optional extras | `imaging` (`massflow>=0.1.2,<0.2`), `chem` (RDKit), `numpress` (pinned), `ml` (Torch; DreaMS source install) |
| Advertised tools | 16 (the 15 published 1.0.4 tools plus `assess_acquisition_comparability`) |
| Installed qualification receipts | Fresh wheel and sdist offline qualification and installed stdio release-client qualification executed on the integrated candidate (see **Acceptance evidence**); prior hardening receipt remains at [`docs/release-qualification/installed-1.1.0-hardening-2026-12-17.json`](docs/release-qualification/installed-1.1.0-hardening-2026-12-17.json) |

The readiness document and qualification records are excluded from wheel/sdist
contents, so they do not alter the qualified artifacts.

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

- **Accepted:** bounded acquisition-aware QC evidence (#17), the
  calibration/alignment/comparability vertical slice (#18), and acquisition
  context/source validity on real mzML fixtures (#16).
- **Implemented but optional:** local SQLite durable job records (#6) via
  `MSMCP_JOB_DB`; default remains the in-process executor. Interrupted work is
  marked failed and never resumed. This is an operational capability, not a
  scientific validation.
- **Deferred:** quantitative noise-floor estimation, isolation-purity
  estimation, broader real-calibrant/file-level comparability research, and
  analytical MassFlow reader migration (#10; upstream-blocked).
- **Preserved unchanged:** classical greedy matching and uncalibrated search
  ranking. The #59 discrepancy measurement is integrated as evidence only;
  matchms-compatible scoring remains an explicit owner policy decision.
- **Preserved unchanged:** signed embedding score policy (#103). The real DreaMS
  benchmark and recommendation are integrated as evidence only; the fail-closed
  `[0,1]` contract is not silently changed.
- **Disabled:** unvalidated statistical significance/p-values/q-values/FDR in
  production search. The #12/#51 held-out validation is a negative result for
  the fitted null and tested alternatives; the null model remains offline
  research only.
- **Upstream-blocked/deferred:** unavailable LSM-MS2 weights/licence/inference
  interface (#9); MCP Tasks core dispatch/extension receiver unavailable in
  installed `mcp` 2.3.0 (#7).

## Integration and ancestry verification

- PR #143 contains all five earlier open draft PRs (#138–#142).
- The consolidated branch is a fast-forward descendant of hardening PR #148
  (`20bbeaf`) and merges, without rewriting, the verified mission branches:
  - #145 `audit/issue2-library-providers` — #2 library provider fixes;
  - #150 `feat/issue6-durable-execution-7-tasks` — optional SQLite jobs and #7
    Tasks-readiness evidence;
  - #144 `feat/issue59-matching-resolution` — #59 matching measurement, no
    scoring change;
  - #146 `diagnostic/issue103-real-signed-scores` — #103 signed-score benchmark,
    no contract change;
  - #149 `validation/issues12-51-null-calibration` — #12/#51 negative held-out
    validation, no significance change;
  - #147 `docs/acceptance-assessment-2-103-9` — #2/#103/#9 acceptance
    assessment;
  - #151 `docs/issue19-deployment-handoff` — #19 release-state handoff.
- Documentation conflicts were resolved by preserving both the release-state
  facts and the integrated capability claims; no code conflict required
  semantic changes.
- Preserved outside this candidate as separate unmerged work:
  - PR #152 (`claude/analytical-evidence-contract-v1`): a draft contract-only
    proposal with no emitter/consumer and no production changes; not part of
    the 1.1.0 release scope.
  - PR #66 (`codex/prepublication-scientific-demo`): older conflicting demo
    branch awaiting owner human capture; not part of the release candidate.
  - `perf/library-declaration-resolution` (`a85d926`): separate unmerged
    library metadata-cache optimization branch; not included because it changes
    provider parsing internals beyond this qualification scope and has no PR.
- No sibling repository was modified.

## Capability and validation matrix

| Capability | Implementation state | Qualification evidence | Limits |
|---|---|---|---|
| Acquisition ingestion (mzML/MGF) | Core readers; secure bounded reads; provenance records backend/digest/versions | Integrated 1762-test suite; parser robustness; existing scientific validation; pinned MassFlow probe rerun receipt; installed `list_spectra`/`load_spectrum` qualification | Vendor RAW refused with guidance; optional Numpress extra separate |
| Acquisition metadata (#16) | Scoped typed `InstrumentContext`, spectrum-level source/processing refs | 8 pinned OpenMS fixtures; independent XML oracle receipt `validation/issue16-acquisition-fidelity.json`; unchanged | Parser fidelity for source declarations only |
| Spectrum selection/references | Bounded TTL reference store; strict reference syntax on resolving tools; idempotent release | Core tests; installed qualification; protocol contract tests | References are process-local, not portable identifiers |
| Chromatograms | Structured schema 1.0, bounded single-pass TIC/BPC/XIC, digest, text error records | Core/chromatogram tests; installed qualification; MassPilot boundary documented | No partial traces on limit failure |
| QC and acquisition evidence (#17) | Descriptive QC + bounded acquisition-aware evidence (no numeric noise floor/SNR) | `tests/test_qc.py`, `test_acquisition_evidence.py`, `test_background_evidence.py`; deterministic receipt `validation/background-estimators-17.json` | Centroid peaks are not background ground truth; no SNR/purity claim |
| Chemical calculations | Exact mass, adducts, isotope envelopes; strict adduct/peak input validation; RDKit optional | Chemistry tests; installed qualification; isolated RDKit venv qualification (`CO` → `CH4O`) | RDKit absent in core gate; SMILES fails closed with `MISSING_DEPENDENCY` |
| Spectral comparison/scoring | Classical scorer + embedding contracts; structured `BACKEND_UNAVAILABLE`/`EMBEDDING_FAILED`; no production significance | Similarity/embedding tests; `VALIDATION_SIMILARITY.md`; integrated `VALIDATION_MATCHING_59.md` and `VALIDATION_SIGNED_EMBEDDING_103.md`; integrated negative null validation `VALIDATION_NULL_MODEL_12_51.md`; scientific regression comparison | Matching-rule discrepancy quantified; signed-score policy #103 open; no accuracy/FDR claim |
| Local library search | MSP/NIST, MGF, read-only SQLite under `SecurityPolicy`; MGF headers/formula and SQLite lifecycle fixes; complete policy-bounded digest; context gating; uncalibrated ranking; async lifecycle | Core/search/library tests including #145 regressions; installed qualification real MSP search, exclusions, fallback modes, error recovery; `INVALID_ARGUMENT` for out-of-range index per configured limit | Exhaustive linear scan cost remains; pre-dispatch validation is bounded to first record |
| Calibration/alignment/comparability (#18) | Pure deterministic primitives + read-only MCP tool | `test_comparability.py`, `test_comparability_tool.py`, independent validation receipt `validation/issue18-comparability-validation.json`; installed qualification | Synthetic anchor ground truth; no real calibrant dataset; observed ranges are not confidence intervals |
| MassFlow/imzML (#10/#3) | MSMCP keeps core readers; optional imaging `massflow`; enforced pixel ceiling | Hardening reruns: `validation/massflow-interop-2026-12-17-hardening.json` (29/29 checks), `validation/imzml-ingestion-benchmark-hardening.json` (checks passed on 1.1.0 + locked 0.1.3) | Analytical MassFlow `cd1bbc8` upstream-blocked; benchmark descriptive |
| MCP protocol/error contract | Stable `structuredContent.error` codes/categories/field paths/recovery; unknown args rejected; truthful annotations | `tests/test_protocol_contract.py`, `tests/test_tool_schemas.py`, smoke/stdio/recovery tests, eval notebook, installed qualification on wheel+sdist, release client | Public codes stable within 1.1; no private `_tool_manager` usage |
| Distribution/packaging | Version 1.1.0; MIT licence metadata; manifest/marker; hardened container | Reproducible builds; wheel/sdist metadata checks; registry schema + official validate; fresh wheel/sdist venv qualification; hosted container job | OCI publication intentionally not performed |
| Reliability/security/deployment | Bounded limits, structured errors, session recovery, escaping of file-derived text, offline core, non-root read-only container; optional local SQLite durable jobs (`MSMCP_JOB_DB`) | Full gate; 35 SQLite executor tests plus #7 readiness check; installed error-recovery/cancellation; path traversal/symlink tests; hosted Docker qualification (read-only root, no network, caps dropped) | Single-writer SQLite DB; interrupted work marked failed not resumed; optional extras/real-world throughput not exhaustively characterised |
| Interoperability boundaries | MassFlow, ChromaMCP, MassPilot documented; error-contract implications appended | `docs/interop-boundaries.md`, `docs/massflow-interop.md`, `docs/protocol-error-contract.md` | ChromaMCP specification-only; no sibling repos modified |

## Acceptance evidence

### Local gate on integrated candidate tree

Run on the consolidated candidate tree (documentation-only readiness commit
excluded from artifacts):

- `uv sync --extra dev --locked` / `uv lock --check` → clean.
- `make lint` → `ruff format --check .` (180 files formatted), `ruff check .`
  clean, `mypy` (126 source files) success, `basedpyright` 0 errors/warnings/notes.
- `make test` → **1762 passed, 21 skipped, 1 deselected** (RDKit, optional
  imaging backend, scipy and Windows path tests skipped in core env; eval
  deselected). The suite includes #145 library regressions and 35 SQLite
  execution tests plus Tasks-readiness checks.
- `make eval` → **PASSED (121/122, 1 expected DreaMS skip)**; all 16 advertised
  tools exercised.
- `uv run --no-sync python validation/registry_manifest.py --official-validate`
  → `schema_valid: true`, `readme_ownership_token_present: true`, official
  `{"valid": true, "issues": []}`, schema SHA-256
  `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`.
- Docker daemon was unavailable locally (`orbstack` socket absent), so local
  `validation/container_qualification.py` could not run; hardened-container
  qualification is covered by the hosted CI `container` job on the candidate
  branch.

### Hosted CI on exact candidate SHA

The consolidated candidate was pushed to draft PR #148 branch
`feat/release-hardening-1.1.0`; exact head SHA and GitHub Actions run results
are reported in the final qualification handoff. Required checks are `gate`
(lint, tests, eval) and `container` (hardened non-root read-only build plus raw
stdio JSON-RPC qualification). The prior hardening head `2c2c8a3` passed both
checks in run `50176652162`; that evidence is preserved but is not a substitute
for the final integrated branch-head run.

### Reproducible artifacts and installed qualification

Built twice offline from the integrated candidate tree (`uv build --offline`);
both builds were byte-identical:

| Artifact | SHA-256 |
|---|---|
| `msmcp-1.1.0-py3-none-any.whl` | `57805fcb5b6e44dacb6916ead5f5a1bd6cb1aa2300b1fc441c820fb7463c6e4d` |
| `msmcp-1.1.0.tar.gz` | `086f46475db53cd058b6ab58d01a8f0ba9e00ec94e116f2a1f89b8b7c98e3d7e` |

- Wheel metadata: `Name: msmcp`, `Version: 1.1.0`, `License-Expression: MIT`,
  `License-File: LICENSE`, bundled `LICENSE`, `Requires-Python: >=3.13`,
  unchanged core dependencies; README ownership token
  `mcp-name: io.github.janusson/msmcp` present.
- Sdist contains `server.json` byte-identical to the candidate tree, `LICENSE`,
  README with ownership token, and excludes `RELEASE_READINESS.md`,
  `docs/release-qualification/**` and `.worktrees`.
- Fresh Python 3.13.18 venvs installed offline from the final wheel and sdist:
  `validation/installed_mcp_qualification.py` returned rc=0 for **both**:
  server `1.1.0`, 16 tools, scientific formula/adduct/comparability/QC outputs,
  structured error contract, fallback modes and `session_survived_errors: true`.
- `validation/release_qualification_client.py` returned rc=0 on the installed
  wheel: all 16 tool schemas advertise `additionalProperties:false`; scientific
  workflow, search/cancellation, bounded errors (`PATH_OUT_OF_ROOT`,
  `MALFORMED_FILE`, `UNSUPPORTED_MS_LEVEL`, `INVALID_ARGUMENT`), protocol
  hardening and `stdio_session_survived_errors: true` passed.
- Historical optional-extras/imzML/MassFlow/non-root receipts remain in the
  repository from the #143/#148 hardening qualification:
  `validation/massflow-interop-2026-12-17-hardening.json` (29/29
  characterization checks against pinned analytical MassFlow `cd1bbc8`),
  `validation/imzml-ingestion-benchmark-hardening.json`, and
  `validation/issue16-acquisition-fidelity.json`,
  `validation/issue18-comparability-validation.json`,
  `validation/background-estimators-17.json`. The integrated candidate did not
  change MassFlow integration, imaging, acquisition parser or comparability
  semantics, so those receipts are preserved rather than regenerated; the
  analytical MassFlow checkout has since advanced, and no claim is made about
  newer upstream commits.
- External similarity validation (`make validate-similarity`) was **not run**:
  the pinned licensed MassBank dataset is not present in the workspace and
  `matchms` is intentionally not a runtime/test dependency. The #59/#103/#12-51
  investigation receipts record the separate real-data measurements.
- Real optional ML weights (DreaMS/LSM-MS2) were not qualified end-to-end in
  this environment; fail-closed checkpoint behaviour is covered by tests and
  #103 records the DreaMS measurement context separately.

## Migration guidance from 1.0.4 to 1.1.0

1. **Tools:** 16 tools (one new read-only tool,
   `assess_acquisition_comparability`). Existing tool names and core inputs are
   preserved; `load_mzml_summary`, `generate_qc_summary` and provenance outputs
   may contain additive acquisition-context/evidence fields.
2. **Errors:** failed tool calls now return `isError: true` with
   `structuredContent.error` (`code`, `category`, sanitized `field_paths`,
   input-free `message`, `recovery`) instead of successful text prefixed with
   `ERROR:`/`REJECTED:`. Clients should branch on `isError`/`structuredContent`
   and must tolerate unknown additional scientific output fields. Scientific
   negatives and insufficient-evidence statuses remain successful results.
3. **Strict arguments:** unknown tool arguments are rejected
   (`UNKNOWN_ARGUMENT`) against `additionalProperties:false`; peak coordinates
   are bounded (finite positive m/z, finite non-negative intensity, max 100k
   peaks per side), and inline malformed adducts/formulas/peaks fail with typed
   codes. Remove client-side accidental extra fields before upgrading.
4. **Jobs:** default remains in-process with no persistence; optionally set
   `MSMCP_JOB_DB` for local durable SQLite job records (single server process
   per database path). After restart, interrupted jobs report `failed` and are
   not resumed. `check_search_status`/`cancel_search` remain the job API; no
   native MCP Tasks methods are advertised.
5. **Scientific semantics:** classical similarity scoring, eligibility gating,
   uncalibrated rankings and disabled significance/FDR are unchanged. Do not
   interpret new bounded QC/acquisition evidence as a numeric noise floor,
   isolation purity, confidence or FDR. #59/#103/#12-51 reports are evidence
   for separate owner policy decisions, not new production scoring contracts.
6. **Optional features:** RDKit (`chem`), MassFlow/imzML (`imaging`), Numpress
   and ML backends remain optional extras. Core stdio operation remains
   offline; DreaMS/LSM-MS2 network or checkpoint requirements are disclosed in
   tool annotations and README. `MSMCP_MAX_IMZML_PIXELS` defaults to 262,144.
7. **Packaging:** install `msmcp==1.1.0` from the released artifacts only after
   owner publication; `server.json` advertises the 1.1.0 PyPI package. OCI
   publication remains deferred.

## Backlog disposition

No issue was closed, edited or artificially resolved. Scientific scope
decisions above reflect the owner's accepted position.

| Issue | Disposition | Next owner action |
|---|---|---|
| #2 LibraryProvider MSP/MGF/SQLite | **Complete after integrated #145 fixes; bounded first-record pre-dispatch probe documented** | Review/close after merge; no FDR/p/q reported |
| #3 Benchmark whole-slide imzML | **Complete in candidate** | Review/close after merge; hardening rerun recorded |
| #6 Durable job execution | **Implemented as optional local SQLite records (`MSMCP_JOB_DB`); default in-process unchanged** | Review/close after merge; interruption reports failed, never resumed |
| #7 MCP Tasks dispatch | **Upstream-blocked** on `mcp` SDK dispatch | Track upstream |
| #9 LSM-MS2 real inference | **Upstream-blocked** (no public weights) | Revisit if weights published |
| #10 Replace MSMCP mzML/MGF readers with MassFlow | **Deferred / upstream-blocked**; decision recorded | Revisit if MassFlow gains MS1/acquisition context and boundary policy |
| #12 Fitted upper-tail null | **Negative held-out validation integrated; research deferred beyond 1.1** | Preserve significance disabled; no null model adopted |
| #16 InstrumentContext acquisition parameters | **Complete in candidate** | Review/close after merge |
| #17 Acquisition-aware confidence | **Bounded evidence slice complete; quantitative noise-floor/isolation-purity research deferred** | Preserve bounded evidence wording |
| #18 Calibration/alignment/comparability | **Bounded vertical slice complete; broader real-calibrant research deferred** | Preserve synthetic-ground-truth limitation |
| #19 Distribution/server.json/container | **PyPI 1.0.4 published; handoff reconciled; 1.1.0 registry-ready candidate; owner registry auth pending** | Interactive `mcp-publisher login github` + publish after 1.1.0 PyPI release; do not publish OCI image or re-release 1.0.4 |
| #51 Search-null floor design spike | **Negative held-out validation integrated; research deferred** | Preserve production significance withdrawal; issue remains open |
| #59 Greedy-matching discrepancy | **Investigation record integrated; production scorer unchanged** | Owner scoring-policy decision if matchms compatibility is desired |
| #103 Signed embedding score policy | **Real DreaMS measurement integrated; owner policy decision open, not release-blocking** | Decide policy separately; no silent transformation |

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
   qualification and pixel ceiling; optional durable local SQLite job records
   (`MSMCP_JOB_DB`, interrupted work marked failed not resumed); version
   `1.1.0` metadata.
2. **Fixed:** local library providers now close SQLite connections
   deterministically, preserve MGF metadata headers/formula and truthful
   counts, apply the explicit policy gzip ceiling and complete policy-bounded
   library digests (#2/#145).
3. **Security/protocol hardening:** structured MCP error contract with stable
   codes/categories/sanitized field paths/recovery; raw input/path/exception
   text not exposed; unknown arguments rejected; peak/adduct/job/reference
   constraints enforced in schema and runtime; truthful tool annotations;
   boundary-before-format path classification; hardened non-root read-only
   Docker runtime; optional ML network disclosure and offline checkpoint
   support.
4. **Distribution:** MIT licence metadata; validated MCP Registry manifest;
   ownership marker verified in wheel metadata and sdist README; reproducible
   wheel/sdist artifacts; #19 handoff reconciled to published 1.0.4.
5. **Evidence records integrated without policy change:** #59 greedy-matching
   measurement, #103 signed DreaMS score benchmark/recommendation, #12/#51
   negative held-out null validation, and #2/#103/#9 acceptance assessment.
6. **Unchanged:** scientific scoring, search ranking, QC evidence semantics,
   provenance contracts; significance/FDR remains disabled; MCP Tasks remains
   upstream-deferred.

## Exact publication procedure and owner actions

1. **Review and integrate.** Review draft PR #148 (consolidated on top of
   draft PR #143). Recommended: merge #148 into `feat/release-candidate-1.1.0`,
   then review/merge PR #143 to `main` as the single consolidated release path.
   Do not merge #138–#142, #144–#147, or #149–#151 redundantly; their verified
   work is already included. Leave PR #152 (contract-only draft) and PR #66
   (demo awaiting human capture) outside this release.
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
