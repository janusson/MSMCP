# MSMCP release readiness

## MSMCP 1.2.1 corrective release — source verified; NOT YET PUBLISHED (reconciled 2027-01-01)

**Status: GO for owner-approved publication after verifying the final release
commit on `main`; publication, tag creation, Registry publication and site
updates were NOT performed and remain HOLD pending explicit owner
authorization.** The verified release-code baseline is
`34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce`; hosted CI run `53034324785` passed
both `gate` and `container` on that exact commit (2026-12-31). The
documentation-only reconciliation commit after that baseline changes only
Markdown files: the wheel remains byte-identical, but the sdist identity must
be rebuilt and confirmed from the final `main` commit before tagging. `1.2.0` publication
was withheld: its tag `1.2.0` (object
`2d5ffc3609a216f7b590dc23f1221984cf7e5d17`, commit `dc91e64`) omits the
endpoint correction and is preserved unchanged, never to be moved or deleted.
Publish run `52594704420` passed `gate and build` and completed **cancelled**
without uploading to PyPI; its deployment has no pending approval and no
pending deployment remains. Verified 2027-01-01: PyPI latest is `1.1.0`
(releases `1.0.2`, `1.0.3`, `1.0.4`, `1.1.0`; no `1.2.0` or `1.2.1`); GitHub
Releases latest is `1.1.0` (no `1.2.0` or `1.2.1`); the public MCP Registry
lookup for `io.github.janusson/msmcp` returns `count: 0` (no entry at any
version, including published `1.1.0`); no remote `1.2.1` tag exists. `1.1.0`
remains published (tag `1.1.0` at
`4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, 2026-12-17).

### Candidate identity

| Item | Value |
|---|---|
| Repository | `janusson/MSMCP` |
| Latest published release | `1.1.0` (GitHub Release and PyPI, 2026-12-17); public MCP Registry entry still absent (verified 2027-01-01) |
| Pre-correction baseline | `dc91e64452e6e1c7bb712e08b9ea25d9592f5326` (PR #164) |
| Verified release-code baseline | `34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce` (PR #166 merge `c85962c`, PR #165 merge `af0f2b0`, PR #169 merge `34fa38e`) |
| Post-baseline reconciliation | Documentation-only commit on `main` after `34fa38e`; does not change source, tests, dependency locks or wheel bytes, but changes the sdist because docs are included |
| Preserved public tag `1.2.0` | tag object `2d5ffc3609a216f7b590dc23f1221984cf7e5d17` at `dc91e64`; unchanged, unpublished, superseded |
| Corrective merge | PR #166 at `c85962c32235fabf1d29988da56351ed485099d9`; qualified PR head `6664d1645cb76a5a0dcb79d07ef9df4c21c896f4` |
| Code-fix commit | `9e31b9d020aa9cd6fea96cf7522ed8858109da21` (stable cosine endpoints at `+1`/`-1`) |
| Dependency merge | PR #165 at `af0f2b0d73530bf789e1c00cae9c62fc8a3f2833`; verified `pynumpress==0.1.5` retained in `pyproject.toml` and `uv.lock`, Dependabot `>0.1.5` ignore present |
| Package version | `1.2.1` in `pyproject.toml`, `uv.lock`, `CITATION.cff`, `server.json`, `CHANGELOG.md` |
| Python requirement | `>=3.13` |
| Advertised tools | 16 |
| Excluded from release | Website maintenance and future dependency upgrades (`msmcp-site` `origin/main` `86075d1cfab45c7ec68ee5f34510097ed8883bf6` still pins published `1.1.0`; owned separately and untouched) |

### Defect corrected and reproduction on tag `1.2.0`

On the `1.2.0` tag (temporary extraction, `MSMCP_EMBEDDING_BACKEND=mock`), with
unit-normalised mock embeddings the raw dot product could round outside
`[-1, 1]`. Observed failures: `dreams` identical peaks
`[[100.0, 13.7], [117.3, 27.4]]` → `invalid similarity score 1.0000000000000002`;
`lsm-ms2` identical peaks `[[100.0, 8.0], [117.3, 21.4]]` →
`1.0000000000000002`; a controlled anti-parallel embedder stub with
`dot(u, -u) == -1.0000000000000002` → invalid score for both `dreams` and
`lsm-ms2`. The correction (`src/msmcp/models/scoring.py`) uses the stable
unit-vector identity near both `+1` and `-1` and snaps only float64 round-off
within `1e-12` of a signed endpoint; non-finite and genuinely out-of-range
scores still raise, and classical `[0, 1]` validation remains exact. Both
similarity/search callers assign the snapped score. `tests/test_similarity.py`
covers both endpoints (`dreams` and `lsm-ms2`), identical embeddings, ordinary
valid scores, materially invalid scores, non-finite results and classical
scoring. These are software endpoint checks, not real-model validation.

### Requalification evidence (verified baseline `34fa38e`; 2027-01-01; macOS arm64, Python 3.13.18, `uv` 0.13.12, locked `dev` extras)

The earlier candidate local receipts remain valid where the artifact bytes or changed surface are identical: `src/`, `tests/`, `pyproject.toml`, `README.md` and `server.json` did not change between the qualified PR head `6664d16` and baseline `main` `34fa38e`; the wheel is byte-identical. The merges through `34fa38e` changed `uv.lock`, dependency configuration and docs, so the local gate and sdist install/harnesses were rerun on exact `34fa38e`.

The later documentation-only reconciliation commit changes Markdown documentation only. It leaves `src/`, `tests/`, `pyproject.toml`, `README.md`, `server.json`, `uv.lock` and the wheel unchanged, while the sdist hash necessarily changes because documentation files are included in the sdist. Before an owner creates the release tag, verify hosted `gate` and `container` on the final `origin/main` commit, rebuild both artifacts from that exact commit, and record the final sdist hash/install receipt; do not publish an artifact whose hash was not verified from the tagged commit.

| Check | Verified result |
|---|---|
| `uv lock --check --offline` | resolved 116 packages cleanly (version synchronized) |
| `make lint` | exact `34fa38e` passed: `ruff format --check .` (210 files), `ruff check .`, `mypy` (no issues, 132 source files), `basedpyright` (0 errors/warnings/notes) |
| `make test` | exact `34fa38e`: **1831 passed, 21 skipped, 1 deselected** (skips: 18 imaging extra absent, 1 RDKit/chem extra absent, 1 SciPy absent, 1 Windows path semantics) |
| `make eval` | exact `34fa38e`: notebook 121 passed, 0 failed, 1 expected optional real-DreaMS skip; pytest eval 1 passed, 1 deselected |
| `make validate-similarity` | reused unchanged candidate receipt: clean skip, rc=0 (`MSMCP_VALIDATION_DATA` unset, nothing downloaded; script/data unchanged by final merges); not scientific validation |
| `tests/test_similarity.py` focused | reused unchanged candidate receipt: 85 passed (`src/` and tests unchanged after PR #166) |
| Clean package build | baseline `34fa38e` rebuilt twice offline, byte-identically: `msmcp-1.2.1-py3-none-any.whl` (229,225 bytes, SHA-256 `9f6b0194b855648760ce89203b4be6c8b330f82a31ccaa1747eb1d317a45ea3b`, byte-identical to the qualified candidate wheel; unchanged by the docs-only reconciliation) and `msmcp-1.2.1.tar.gz` for `34fa38e` (1,381,118 bytes, SHA-256 `dd339be5894aac7cb235894f3988d3022c3b3beeeba12f99c233949fe288a26b`; sdist of the final commit must be rebuilt and rehashed) |
| Artifact metadata | wheel: `Version: 1.2.1`, `License-Expression: MIT`, `Requires-Python: >=3.13`, extras `chem/dev/imaging/ml/numpress/test`, `pynumpress==0.1.5`, entry point `msmcp = msmcp.server:main`, `dist-info/licenses/LICENSE`; sdist includes `server.json` and updated `uv.lock`/docs, excludes `RELEASE_READINESS.md` |
| Clean wheel install | reused exact-byte candidate receipt: fresh Python 3.13.18 venv: `importlib.metadata.version('msmcp') == '1.2.1'`, `bin/msmcp` present |
| Clean sdist install | rerun on baseline `34fa38e` sdist: fresh Python 3.13.18 venv installed offline; version `1.2.1`, `bin/msmcp` present; repeat on the final-commit sdist before tagging |
| `validation/installed_mcp_qualification.py` | rerun rc=0 against exact-`34fa38e` fresh sdist install; reused candidate receipt for the byte-identical wheel; server version `1.2.1`, protocol `2025-11-25`, 16 tools, structured error recovery, `session_survived_errors=true` |
| `validation/release_qualification_client.py` | rerun rc=0 against exact-`34fa38e` fresh sdist install; reused candidate receipt for the byte-identical wheel; protocol `2025-11-25`, version `1.2.1`, all 16 schemas reject unknown arguments, bounded error codes, search/lifecycle/chromatogram/QC/comparability passed, `stdio_session_survived_errors=true` |
| `validation/registry_manifest.py --official-validate` | rerun rc=0 on exact `34fa38e`: `schema_valid: true`, no schema errors, README ownership token present, schema SHA-256 `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`, official validator `{"valid": true, "issues": []}` |
| Hosted CI on PR heads and verified baseline | PR #166 head `6664d16` run `52989005447` `gate`+`container` success; merge `c85962c` run `53030577437` success; dependency merge `af0f2b0` run `53033904108` success; baseline `34fa38e` run `53034324785` `gate` and `container` both success (2026-12-31); final docs-only commit must also pass hosted `gate` and `container` before tagging |
| Container locally | Not rerun: local Docker unavailable; hosted `container` job passed in run `53034324785` on baseline `34fa38e`; hosted `container` must also pass on the final docs-only commit before tagging |
| Published-state verification (2027-01-01) | PyPI latest `1.1.0` (files hashes match recorded); GitHub Releases latest `1.1.0`; no `1.2.0`/`1.2.1` on either; Registry search `count: 0`; remote `1.2.0` tag preserved at `dc91e64`; no remote `1.2.1` tag; cancelled 1.2.0 publish run has no pending deployment |
| Real DreaMS / LSM-MS2 inference | Not run: not installed / weights unavailable upstream (#9 remains open/upstream-blocked); mock and controlled-stub endpoint results do not imply real-model validation |

### Dependency guard — Dependabot limitation

PR #165 was initially observed installing `pynumpress 0.2.0` instead of the
qualified `pynumpress==0.1.5`, producing 282 failures reporting
`MissingNumpressDependencyError`. The version guard in `src/msmcp/mzml.py` was
not weakened. The candidate branch `deps/pr165-pynumpress-015` at `fbc0155`
restored the qualified pin and added a Dependabot version `ignore` for
`pynumpress` above `0.1.5`; PR #165 was merged at `af0f2b0` with those fixes.
Verified on baseline `main` `34fa38e`: `pyproject.toml` requires
`pynumpress==0.1.5` for both `test` and `numpress` extras, `uv.lock` resolves
`pynumpress 0.1.5`, `src/msmcp/mzml.py` still rejects every other version, and
`.github/dependabot.yml` retains the `>0.1.5` ignore rule. Recorded
limitation: in `dependabot-core`, a version `ignore` also filters security-update
candidate versions; Dependabot alerts remain independent and visible, but a
future qualified `pynumpress` version above `0.1.5` requires fresh qualification
and a manual configuration update. Dependency upgrades and website maintenance
remain separate from this corrective release.

### Disposition and minimum owner actions

Disposition: **GO for owner-approved publication after final-commit
verification on `main`; publication, tag creation, Registry publication and
site updates remain HOLD pending explicit owner authorization.** No unresolved
software blocker was found. Outstanding
limitations are external: real DreaMS/LSM-MS2 inference/weights remain
unavailable upstream (#9), the public MCP Registry entry is absent for every
version including published `1.1.0`, and website synchronization is owned by
the separate site workstream.

1. Owner verifies the final `origin/main` commit (which includes the
   docs-only reconciliation after baseline `34fa38e`): hosted `gate` and
   `container` must pass on that exact commit, and artifacts must be rebuilt and
   installed from it. The wheel remains `msmcp-1.2.1-py3-none-any.whl` SHA-256
   `9f6b0194b855648760ce89203b4be6c8b330f82a31ccaa1747eb1d317a45ea3b`; the sdist
   of the final commit must be rebuilt and its hash recorded (baseline
   `34fa38e` sdist was SHA-256
   `dd339be5894aac7cb235894f3988d3022c3b3beeeba12f99c233949fe288a26b`).
2. Owner creates **new** annotated tag `1.2.1` on that exact final `main`
   commit after those checks pass; never modify, move or delete tag `1.2.0`
   (still at `dc91e64`).
3. Push the `1.2.1` tag and approve the trusted-publishing workflow's protected
   `pypi` environment after the wait timer. Do not rerun `52594704420` or
   publish `1.2.0`.
4. Verify PyPI serves `msmcp==1.2.1` and GitHub Release `1.2.1` exists with the
   expected metadata and artifact hashes; then clean-install `msmcp==1.2.1` from
   PyPI and rerun the installed/Registry harnesses from an exact detached
   checkout of tag `1.2.1`.
5. Owner-interactive MCP Registry publication only after PyPI `1.2.1` exists
   (`docs/registry-publication-1.2.1.md`), verify the live entry, then close #19.
   Site synchronization remains separate (`docs/msmcp-site-1.2.1-handoff.md`);
   the site currently pins published `1.1.0`, is owned separately, and must not
   deploy the stale local `release-sync/msmcp-1.2.0-candidate` branch. No OCI
   image.
6. PR #165 is already merged at `af0f2b0` with the qualified
   `pynumpress==0.1.5` pin and Dependabot `ignore` rule; handle any other
   dependency upgrades separately. Issue state verified 2027-01-01: #2 and #103
   (implemented in `1.2.1`) and #12/#59 (research/deferred records) are closed;
   #17 and #51 remain open research-only, #7/#9/#10 remain upstream blockers, and
   #19 remains the owner publication/Registry action. MSMCP stays
   maintenance-only after closeout.

### Remaining scientific limits

The signed embedding contract is a score-domain/presentation contract, not a
scientific validation of embedding quality. Real DreaMS/LSM-MS2 inference
qualification is still missing on this host; mock and controlled-stub endpoint
checks are software evidence only, not real-model validation. Production search
significance/p-values/q-values/FDR remain disabled;
classical/embedding comparisons remain uncalibrated similarity rankings, not
identifications or probabilities. No new scientific validation was claimed or
performed in this requalification.

---

## Historical record: MSMCP 1.2.0 release candidate — WITHHELD and SUPERSEDED by 1.2.1 (revised 2026-12-30)

> The section below is the historical 1.2.0 candidate designation. `1.2.0`
> publication was withheld and is superseded by `1.2.1`; the `1.2.0` tag at
> `dc91e64` is preserved unchanged. See the `1.2.1` section above for the current
> candidate, artifact hashes and owner actions.

**Status: HOLD for publication; GO for owner review/merge. The existing tag
conflict remains an owner-resolved publication blocker.**
This record covers the unreleased 1.2.0 release candidate on the local
`fix/compute-cosine-embedding-roundoff` branch, which has not been pushed,
published, registered or deployed. An owner-created, unsigned annotated tag
`1.2.0` (tag object `2d5ffc3609a216f7b590dc23f1221984cf7e5d17`) exists on
`origin` at baseline `dc91e64`, which does **not** contain the endpoint
correction. Its tag push triggered Publish run `52594704420`: `gate and build`
passed, but the run completed as **cancelled** on 2026-12-30 without uploading
to PyPI. No pending deployment remains. Resolve the existing tag only by
explicit owner decision, never by overwriting or deleting a tag from automation.
MSMCP 1.1.0 remains the latest published release on PyPI
and GitHub Release (tag `1.1.0` at
`4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, published 2026-12-17); PyPI has no
`1.2.0` release and the public MCP Registry entry is still absent. No new
feature, scoring-policy expansion, architecture change or research claim was
added by this requalification; it corrects one numerical endpoint defect and
reconciles release documentation.

### Candidate identity

| Item | Value |
|---|---|
| Repository | `janusson/MSMCP` |
| Latest published release | `1.1.0` (GitHub Release and PyPI, 2026-12-17); public MCP Registry entry still absent |
| Baseline `main` | `dc91e64452e6e1c7bb712e08b9ea25d9592f5326` (merge of PR #164) |
| Consolidation provenance | PR #159 merged at `f4a9c3b`; PR #160 fail-closed scoring guard at `f947f9e`; PR #161 docs at `46bfc09`; PR #162 `uv.lock` numcodecs bump at `71bba48`; PR #164 release-wording corrections at `dc91e64` |
| Candidate branch | `fix/compute-cosine-embedding-roundoff` (local; based on `dc91e64`; not pushed) |
| Candidate code commit | `9e31b9d020aa9cd6fea96cf7522ed8858109da21` (replayed from `a7c9203`; documentation follow-up on the same branch does not change package code but changes sdist bytes — rebuild artifacts from the final branch tip) |
| Existing remote tag conflict | Tag `1.2.0` (object `2d5ffc3609a216f7b590dc23f1221984cf7e5d17`) at baseline `dc91e64` (without endpoint correction), created 2026-12-29; no GitHub Release or PyPI 1.2.0; Publish run `52594704420` completed cancelled on 2026-12-30 without upload and has no pending deployment |
| Package version | `1.2.0` in `pyproject.toml`, `uv.lock`, `CITATION.cff`, `server.json` |
| Python requirement | `>=3.13` |
| Advertised tools | 16 |
| Excluded from candidate | Open dependency PR #165 (its `pynumpress 0.2.0` bump conflicts with the qualified `pynumpress==0.1.5` contract); PR #163 was closed unmerged |

### Defect corrected

`compute_cosine` with embedding scoring (`scoring_method="dreams"` or
`"lsm-ms2"`) computed a raw dot product of unit-normalised embeddings. Valid
identical-spectrum self-matches could round to `1.0000000000000002` (and valid
anti-parallel pairs to `-1.0000000000000002`), which the signed-contract guard
added in PR #160 rejected as `Error [EXECUTION_FAILED]`. This was reproduced
before the fix on the `71bba48` tree and the installed 1.2.0 wheel for
`[[100.0, 13.7], [117.3, 27.4]]` under the mock DreaMS backend
(`dc91e64` has the same scoring code). The correction uses the stable
unit-vector identity near both `+1` and `-1`, snaps only float64 round-off
within `1e-12` of a signed endpoint, still rejects non-finite and genuinely
out-of-range scores, and leaves classical `[0, 1]` scoring/validation
unchanged. Regression tests were verified to fail on `71bba48` and pass with
the fix.

### Requalification evidence (2026-12-30; final local candidate worktree)

Environment: macOS arm64, Python 3.13.18, `uv` 0.13.12, locked `dev` extras
(`uv sync --extra dev --locked`). Artifact hashes and build/install results
below are from this exact candidate tree; rebuild and compare before owner
publication because this record is excluded from the sdist.

| Check | Verified result |
|---|---|
| `make lint` | Passed: ruff format/check, mypy, basedpyright clean |
| `make test` | 1829 passed, 21 skipped, 1 deselected (expected optional imaging/RDKit/SciPy/Windows skips) |
| `make eval` | PASSED: notebook report 121 passed, 0 failed, 1 expected optional real-DreaMS skip |
| Clean package build | Deterministic `msmcp-1.2.0-py3-none-any.whl` (229,224 bytes, SHA-256 `ea2d89678d1d5c084253564a3a73c34fe1f7b50387446e1d06b9771b489fef76`) and `msmcp-1.2.0.tar.gz` (1,377,987 bytes, SHA-256 `ef8b9decc903b641648016354936a70b71152a7ea6138834717191277ef3bc16`), rebuilt twice byte-identically after the runbook status correction |
| Installed wheel and sdist metadata | Fresh Python 3.13.18 venvs installed from the final artifacts; `Version: 1.2.0`, `License-Expression: MIT`, `Requires-Python: >=3.13`; wheel entry point `msmcp = msmcp.server:main`, license at `msmcp-1.2.0.dist-info/licenses/LICENSE`, sdist exclusions and embedded `server.json` verified |
| `validation/installed_mcp_qualification.py` | rc=0 against fresh wheel and fresh sdist installs; server version `1.2.0`, 16 tools, structured error recovery, `session_survived_errors=true` |
| `validation/release_qualification_client.py` | rc=0 against fresh wheel and sdist installs; all 16 tool schemas reject unknown arguments, bounded error codes, real library search, reference lifecycle, chromatogram/QC/comparability outputs passed |
| `validation/registry_manifest.py --official-validate` | `schema_valid: true`, no schema errors, README ownership token present, official validator `{"valid": true, "issues": []}` |
| Real stdio MCP server | Fresh wheel entry point over stdio: protocol `2025-11-25`, server `1.2.0`, 16 tools; original self-match `[[100.0, 13.7], [117.3, 27.4]]` under mock DreaMS/LSM-MS2 returned `**1.0000**` with the mock label. A separate, explicitly labelled controlled embedder stub returned `**-1.0000**` for anti-parallel vectors under both methods; this is software endpoint evidence, not scientific model validation. Invalid peak returned structured `INVALID_PEAK`; unknown argument returned `UNKNOWN_ARGUMENT`; subsequent `ping` succeeded |
| Hosted CI on baseline `main` | Run `52425919851` on `dc91e64`: `gate` and `container` both success; PR #164 run `52424958322` also both success |
| Hosted Publish run on existing tag `1.2.0` | Run `52594704420` on tag at `dc91e64`: `gate and build` success; run completed cancelled on 2026-12-30 without upload; no pending deployment. This tag omits the endpoint correction and must not be published. |
| Hosted CI on candidate branch | Not run: branch is local and not pushed. `gate` and `container` must pass on the exact final merge/release commit after owner authorization, with any GitHub Actions billing lock resolved. |
| Container locally | Not run: local Docker daemon unavailable (`docker info` unavailable, no Docker socket). The hosted `container` job passed on `dc91e64`; it must rerun on the exact final release commit. |
| Real DreaMS / LSM-MS2 inference | Not run: `dreams` and `torch` are not installed and LSM-MS2 weights are unavailable upstream. Test/doc/fixture values using the deterministic mock embedders are labelled `mock (dev/test-only, not a learned model)` and do not imply real-model validation. |

### Disposition and minimum owner actions

Disposition: **HOLD for publication; GO for owner review/merge. Resolve the
existing tag conflict before any publication.**

1. The owner must resolve the existing unsigned tag `1.2.0` at `dc91e64` by
   explicit decision before publication; do not overwrite or delete a tag from
   automation. Run `52594704420` completed cancelled without uploading and has
   no deployment left to approve or reject.
2. Review the local endpoint-fix branch (`9e31b9d`, replayed onto `dc91e64`,
   plus documentation follow-ups); push/open a PR or merge only under explicit
   owner authorization. Do not merge PR #165 as-is; it needs correction because
   `pynumpress 0.2.0` fails the qualified `pynumpress==0.1.5` contract.
3. Require successful hosted `gate` and `container` jobs on the exact final
   `main` release commit. Resolve any GitHub Actions billing lock; do not
   disable safeguards.
4. After approval and tag resolution, tag/release/publish 1.2.0 from the exact
   approved commit via the trusted-publishing workflow; verify PyPI artifacts
   and rerun the installed harnesses from a clean install of the published
   wheel.
5. Refresh `server.json` Registry publication
   (`docs/registry-publication-1.2.0.md`) only after PyPI contains
   `msmcp==1.2.0`; then sync `msmcp-site` following
   `docs/msmcp-site-1.2.0-handoff.md` (site remains on published `1.1.0` until
   then). No OCI image is published.
6. Reconcile #2 and #103 after publication. Keep scientific-validation issues
   #12, #17, #51 and #59 open while independent evidence is missing; #7, #9,
   #10 remain upstream blockers and #19 remains the owner Registry action.
   MSMCP remains maintenance-only after closeout.

### Remaining scientific limits

The signed embedding contract is a score-domain and presentation contract, not
a scientific validation of embedding quality. Real DreaMS/LSM-MS2 inference
qualification is still missing on this host; the earlier MassBank DreaMS
measurement remains bounded to one encoder and one positive-mode slice.
Production search significance/p-values/q-values/FDR remain disabled;
classical/embedding comparisons remain uncalibrated similarity rankings, not
identifications or probabilities. Library validation receipts remain bounded
first-record/content-identity checks with documented TOCTOU limits. No new
scientific validation was claimed or performed in this requalification.

---

# Historical record: MSMCP 1.1.0 release qualification (2026-12-17)

> The sections below are the historical 1.1.0 release receipt. Statements in
> them describe 1.1.0, which remains the published behavior; they are superseded
> for the unreleased 1.2.0 candidate by the section above.

# MSMCP 1.1.0 release qualification and final release receipt

**Status: RELEASED (2026-12-17) — maintenance / feature freeze.** The owner
accepted the integrated qualification assessment and authorized controlled
integration and publication. MSMCP 1.1.0 was merged to `main` at
`4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, tagged `1.1.0`, published to PyPI
through the existing Trusted Publishing workflow, and released on GitHub. No
critical production defect is known. The single remaining release action is
owner-interactive official MCP Registry publication; the repository now moves
to maintenance/feature-freeze mode with no new feature development or research
authorized.

This record covers both the pre-publication integrated qualification and the
final release evidence. The historical 1.0.2 record is at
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
| Release state | **Released 2026-12-17:** `main` `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, annotated tag `1.1.0`, PyPI and GitHub Release published; public MCP Registry entry still absent (owner interactive action) |
| Latest published release | `1.0.4` (tag `1.0.4` → `106e5ca19fdd5b8113d0cf520ba449e78888e803`, PyPI and GitHub Release, 2026-12-17); release 1.0.4 only from tag/released artifacts |
| Package version | `1.1.0` (`pyproject.toml`, `uv.lock`, `CITATION.cff`, `server.json`) |
| Python requirement | `>=3.13` |
| Core dependencies | `mcp[cli]>=2.2.0`, `pydantic>=2.12.5`, `numpy>=1.26.4` (unchanged) |
| Optional extras | `imaging` (`massflow>=0.1.2,<0.2`), `chem` (RDKit), `numpress` (pinned), `ml` (Torch; DreaMS source install) |
| Advertised tools | 16 (the 15 published 1.0.4 tools plus `assess_acquisition_comparability`) |
| Installed qualification receipts | Fresh wheel and sdist offline qualification and installed stdio release-client qualification executed on the integrated candidate (see **Acceptance evidence**); prior hardening receipt remains at [`docs/release-qualification/installed-1.1.0-hardening-2026-12-17.json`](docs/release-qualification/installed-1.1.0-hardening-2026-12-17.json) |

The readiness document and qualification records are excluded from wheel/sdist
contents, so they do not alter the qualified artifacts.

## Final release evidence (2026-12-17)

| Item | Verified result |
|---|---|
| Integrated `main` SHA | `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa` (merge of PR #143; tree identical to qualified candidate `32e1b16` and code SHA `e75d31a`) |
| Integration provenance | PR #148 merged into `feat/release-candidate-1.1.0` at merge commit `29ed3dc3e97e39ae4d70e9268de499aff5e07300`; PR #143 merged to `main` at `4f5a89e`. PR #148 tree is identical to `32e1b16`; updated PR #143 tree is identical to #148. |
| Hosted CI on updated PR #143 | [Run 50184581722](https://github.com/janusson/MSMCP/actions/runs/50184581722) on exact `29ed3dc`: `gate` and `container` **SUCCESS** |
| Hosted CI on exact `main` SHA | [Run 50184918288](https://github.com/janusson/MSMCP/actions/runs/50184918288) on exact `4f5a89e`: `gate` (1m45s) and hardened `container` (22s) **SUCCESS** |
| Tag | Annotated tag `1.1.0` → commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa` (tag object `a30e5345bb0d5b3a1ce49b63dde9b730d4067689`) |
| GitHub Release | `MSMCP 1.1.0` published `2026-12-17T23:58:23Z` at <https://github.com/janusson/MSMCP/releases/tag/1.1.0> (non-draft, non-prerelease; no attached assets, PyPI hosts artifacts) |
| PyPI publication | `msmcp 1.1.0` published `2026-12-17T23:57:39Z`/`23:57:40Z` (wheel/sdist) via [Publish run 50185263222](https://github.com/janusson/MSMCP/actions/runs/50185263222) on tag `1.1.0`: `gate and build` and `upload to PyPI` both **SUCCESS** |
| Published wheel | `msmcp-1.1.0-py3-none-any.whl`, size 237,474 bytes, SHA-256 `57805fcb5b6e44dacb6916ead5f5a1bd6cb1aa2300b1fc441c820fb7463c6e4d` — matches rebuilt artifact and recorded qualification hash |
| Published sdist | `msmcp-1.1.0.tar.gz`, size 1,359,060 bytes, SHA-256 `086f46475db53cd058b6ab58d01a8f0ba9e00ec94e116f2a1f89b8b7c98e3d7e` — matches rebuilt artifact and recorded qualification hash |
| Attestations | PyPI PEP 740 publish attestations available for both files at `https://pypi.org/integrity/msmcp/1.1.0/<filename>/provenance`; in-toto `https://docs.pypi.org/attestations/publish/v1` subjects match the published SHA-256 digests |
| Published-package qualification | Fresh Python 3.13.18 venv installed from the actual downloaded PyPI wheel; `validation/installed_mcp_qualification.py` and `validation/release_qualification_client.py` returned rc=0: server `1.1.0`, 16 tools, representative chemistry/adduct/comparability/QC/chromatogram/search outputs, structured error codes and error recovery, `session_survived_errors: true` |
| Registry manifest | Released `server.json` validated against 2025-12-11 schema and official `/v0/validate`; ownership token present in PyPI description; public registry entry **absent** (`count: 0`) |
| Registry owner handoff | [`docs/registry-publication-1.1.0.md`](docs/registry-publication-1.1.0.md) — interactive `mcp-publisher login github`, publish, independent verification, then close #19 |
| Site synchronization handoff | [`docs/msmcp-site-1.1.0-handoff.md`](docs/msmcp-site-1.1.0-handoff.md) — precise 1.1.0 update list for `msmcp-site`, preserving unmerged site branches |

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

### Hosted CI on exact candidate and final main SHAs

- Updated PR #143 head `29ed3dc` (identical tree): run
  [50184581722](https://github.com/janusson/MSMCP/actions/runs/50184581722)
  `gate` + `container` **SUCCESS**.
- Exact `main` SHA `4f5a89e`: run
  [50184918288](https://github.com/janusson/MSMCP/actions/runs/50184918288)
  `gate` + `container` **SUCCESS**.
- Tag `1.1.0` publication: run
  [50185263222](https://github.com/janusson/MSMCP/actions/runs/50185263222)
  `gate and build` + `upload to PyPI` **SUCCESS**.
- Earlier hardening head `2c2c8a3` passed both checks in run `50176652162`;
  preserved as historical evidence.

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

No research or deferred issue was artificially closed. Closed issues have all
acceptance criteria demonstrated by released code/tests/docs; remaining open
issues are research, owner policy or upstream/registry actions.

| Issue | Disposition | Next owner action |
|---|---|---|
| #2 LibraryProvider MSP/MGF/SQLite | **Shipped in 1.1.0 with #145 fixes; kept open for the literal whole-library pre-dispatch criterion.** Provider pre-dispatch validation is deliberately bounded to the first record; later-record corruption can still surface as a failed background job. | Decide whether whole-library pre-dispatch validation is worth an explicit design change; no FDR/p/q claim. |
| #3 Benchmark whole-slide imzML | **Closed 2026-12-17 — acceptance criteria demonstrated in 1.1.0** | None; benchmark/ceiling/failure evidence retained. |
| #6 Durable job execution | **Closed 2026-12-17 — acceptance criteria demonstrated in 1.1.0** | None; optional SQLite executor, default remains in-process, interrupted jobs fail honestly. |
| #7 MCP Tasks dispatch | **Open — upstream-blocked** on `mcp` SDK dispatch/extension receiver | Track upstream; do not invent a competing protocol. |
| #9 LSM-MS2 real inference | **Open — upstream-blocked** (no public weights/licence/inference interface) | Revisit only if upstream publishes weights. |
| #10 Replace MSMCP mzML/MGF readers with MassFlow | **Open — deferred/upstream-blocked**; decision recorded | Revisit if MassFlow gains equivalent readers and boundary policy. |
| #12 Fitted upper-tail null | **Open — research; negative held-out validation integrated** | Preserve significance/FDR disabled; no null model adopted. |
| #16 InstrumentContext acquisition parameters | **Closed 2026-12-17 — acceptance criteria demonstrated in 1.1.0** | None; parser/provenance/fixture evidence retained. |
| #17 Acquisition-aware confidence | **Open — bounded evidence slice shipped; quantitative noise-floor/isolation-purity research deferred** | Preserve bounded evidence wording; no numeric SNR/purity claim. |
| #18 Calibration/alignment/comparability | **Closed 2026-12-17 — bounded acceptance criteria demonstrated in 1.1.0** | Broader real-calibrant research remains out of scope under feature freeze; synthetic-ground-truth limitation retained. |
| #19 Distribution/server.json/container | **Open — PyPI/GitHub 1.1.0 publication complete; public MCP Registry entry absent** | Owner interactive `mcp-publisher login github` + publish per [`registry-publication-1.1.0.md`](registry-publication-1.1.0.md), verify entry, then close #19. Do not publish OCI. |
| #51 Search-null floor design spike | **Open — research; negative validation integrated** | Preserve production significance withdrawal. |
| #59 Greedy-matching discrepancy | **Open — investigation record integrated; production scorer unchanged** | Owner scientific-policy decision if matchms compatibility is desired. |
| #103 Signed embedding score policy | **Open — real DreaMS measurement integrated; production contract unchanged** | Owner scientific-policy decision; no silent transformation. |

## Feature freeze and maintenance transition (2026-12-17)

- **Development goal ended.** MSMCP is maintained infrastructure under feature
  freeze. Authorized future work is limited to correctness, security,
  compatibility, release maintenance and concrete downstream integration
  needs; no new feature development or scientific research is authorized.
- **Superseded merged PRs:** #143 and #148 are merged. Component PRs #138–#142
  and #144–#147, #149–#151 were integrated through the #143/#148 stack and are
  superseded; do not merge them redundantly. Their branches and commits remain
  in git history and are not deleted.
- **Unique unmerged work preserved (not deleted, not part of 1.1.0):**
  - PR #152 (`claude/analytical-evidence-contract-v1`) — draft contract-only
    proposal with no emitter/consumer;
  - PR #66 (`codex/prepublication-scientific-demo`) — older conflicting demo
    branch awaiting owner human capture;
  - local/remote `perf/library-declaration-resolution` (`a85d926`) — separate
    unmerged library metadata-cache optimization branch.
- **Release branches/tags:** `feat/release-hardening-1.1.0` and
  `feat/release-candidate-1.1.0` are merged into `main`; tag `1.1.0` pins the
  released tree. Keep branches available for provenance/audit; no branch
  deletion was performed.
- **Owner handoffs:** MCP Registry steps in
  [`registry-publication-1.1.0.md`](registry-publication-1.1.0.md); site sync
  steps in [`msmcp-site-1.1.0-handoff.md`](msmcp-site-1.1.0-handoff.md).
- **Feature-freeze policy:** no new milestone is opened. Optional ML weights,
  real calibrant validation, matchms-compatible scoring (#59), signed-score
  contract (#103), null-model research (#12/#51), MassFlow reader migration
  (#10), LSM-MS2 weights (#9) and MCP Tasks (#7) remain deferred/upstream
  research as recorded above. OCI image publication remains deferred.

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

**Execution record:** steps 1–3 and 6 are complete as of 2026-12-17 (PR #148→#143→`main`, exact-main CI, tag `1.1.0`, Trusted Publishing to PyPI, GitHub Release, feature freeze). Steps 4–5 remain owner actions: public MCP Registry publication (follow [`registry-publication-1.1.0.md`](registry-publication-1.1.0.md)) and site synchronization/deployment (follow [`msmcp-site-1.1.0-handoff.md`](msmcp-site-1.1.0-handoff.md)). Do not repeat steps 1–3 or re-release 1.1.0.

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
5. **Website (owner action).** Follow [`msmcp-site-1.1.0-handoff.md`](msmcp-site-1.1.0-handoff.md):
   existing site branches `chore/sync-published-1.0.4` (`f168b9d`) and
   `chore/site-1.0.4-readiness` (`057661c`) contain unmerged 1.0.4 sync work;
   preserve that work and update the owner-reviewed base to published 1.1.0
   (16 tools, install pin, bounded QC/error/durability wording, tag links,
   contract tests). Deploy only through the site's normal review workflow.
6. **Post-release.** Enter feature freeze/maintenance mode as accepted; future
   changes should be justified by correctness, security, compatibility,
   demonstrated user requirements or concrete downstream integration needs.

**Outcome: GO accepted and executed.** `msmcp 1.1.0` is published with all
executable software, protocol, security, packaging, hosted-CI and
installed-published-artifact checks passing. Remaining items are owner
interactive MCP Registry publication, site synchronization, and explicitly
deferred research/upstream/optional-weight scope rather than unrepaired
critical production defects. The repository is feature-frozen for maintenance.
