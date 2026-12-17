# Issue-by-issue acceptance assessment: #2, #103 and #9

Date: 2026-12-17. Base: `origin/main` at `a56ae15`.

This assessment separates verified code/test evidence from analytical claims.
It is paired with focused draft changes:

- **Issue #2 fixes** — draft PR #145 on branch `audit/issue2-library-providers`:
  concrete provider defects repaired with regression tests; no provider rewrite.
- **Issue #103 measurement and decision report** — draft PR #146 on branch
  `diagnostic/issue103-real-signed-scores`: real-model benchmark, report and
  scientific recommendation; **no production scoring change** and no policy
  adopted.
- **This assessment** — draft PR on branch `docs/acceptance-assessment-2-103-9`.

## Issue #2 — local spectral library providers (MSP, MGF, SQLite)

### Verified acceptance evidence

| Criterion | Status | Evidence |
|---|---|---|
| Registry resolves MSP, MGF (including `.gz`) and documented SQLite store behind `SecurityPolicy` | Met | `get_library_provider` dispatch and `tests/test_library.py`, `tests/test_library_format_parity.py`; out-of-root and unsupported-format refusals covered. |
| Real experimental library ingestion | Met for MSP; derived real-data round trip for MGF/SQLite | Raw MassBank `2026.03` (`MassBank_NISTformat.msp`, SHA-256 `cf49e1…fc269`) read as 139,006 spectra, 0 skipped peakless records; full-file SHA-256 now equals the pinned digest even though the file is 137,309,196 bytes (>64 MiB general provenance cap). A 1,000-spectrum positive-mode MassBank subset round-tripped through SQLite (exact name/precursor/peaks/metadata, deterministic IDs) and a 100-spectrum derived MGF preserved headers/formula. No independent external MGF/SQLite library fixture is committed; parity tests use synthetic fixtures written by the suite. |
| Streaming and bounded memory | Met with documented shapes | Text providers stream record-by-record into bounded chunks; SQLite fetches spectra and peaks per chunk (bounded by `chunk_size` and variable limit). `describe()` still parses the whole library to count and digest, so opening a query pays one streaming pass before scanning; no whole-library peak list is retained. |
| Deterministic candidate ordering | Met | MSP record order, MGF file order and SQLite `ORDER BY id` with peaks ordered by `mz`; repeated SQLite passes returned identical ID order. Ties in search keep first-seen library order. |
| Precursor, polarity, charge and adduct applicability | Met after MGF fix | MSP preserves all headers; SQLite preserves metadata JSON and scalar fields; MGF previously dropped all headers except `NAME`/`TITLE` and hard-coded `formula=None`. Fix preserves every declared header, resolves formula, and allows existing eligibility gates to see charge/adduct/formula; derived-MassBank MGF matched eligibility with precursor delta 0. |
| Complete source identity and digest provenance | Met after fix | Banner/provenance carry path, format, count and SHA-256. Library digest now uses the validated policy size ceiling rather than the 64 MiB provenance cap; real MassBank digest verified. A file mutating during hashing still yields `None` rather than a false digest. |
| Malformed records, empty libraries, error recovery | Partly met; bounded probe limitation explicit | Malformed peak lines, count mismatches, invalid metadata/peaks, missing tables, sidecars and empty libraries are typed/covered. The pre-dispatch `validate()` probe deliberately parses only the first record: corruption beginning later in a text library can still surface as a failed background job with the parser's error. Tested malformed fixtures are first-record corruption. |
| SQLite resource lifecycle and read-only operation | Met after fix | `with sqlite3.Connection` only commits/rolls back and does **not** close the connection; describe, iteration and abandoned generators left connections open. Replaced with deterministic `closing()` in both paths, with a regression test covering describe, early generator close and full iteration. Existing tests verify read-only URI, disabled extension loading, `ATTACH` refusal, sidecar rejection and URI delimiter encoding. |
| Security boundaries and offline behavior | Met after fix | Symlink-resolved root, file-size check and read-only opens existed. Defect found: gzip decompression used the process default size ceiling instead of the explicit `SecurityPolicy` passed to `get_library_provider`, so a small compressed library could inflate past that policy. Provider now carries and enforces the explicit policy ceiling (MSP and MGF), with regression tests. No network/import dependency added; providers are standard-library/local-only. |

### Defects repaired in the focused #2 changes

1. **SQLite connections were never explicitly closed** after `describe()` or
   `iter_spectra()` (including early generator close). Fixed with explicit
   context closing and a tracked-connection test.
2. **MGF provider dropped non-whitelisted metadata headers and `formula`**.
   Preserved all headers and resolved formula like MSP.
3. **MGF `describe().n_spectra` counted raw `BEGIN IONS` lines** rather than
   spectra the parser will actually yield (empty blocks raised only later).
   Count now comes from the same parser; malformed empty block is reported by
   `describe()`.
4. **Explicit policy size ceiling was not applied to inflated gzip bytes.**
   Provider now passes the policy ceiling to both text readers.
5. **Library digest was suppressed above the 64 MiB general provenance cap**,
   returning `null` on the 137 MB real MassBank file. Library digest now covers
   the complete file within the validated policy size ceiling.

### Remaining gaps / notes for #2

- The issue's pre-dispatch criterion is literally stronger than the implemented
  bounded first-record probe. Full pre-dispatch parsing would add a full
  library pass to every dispatch (and is especially costly on 10⁵–10⁶-spectrum
  libraries); this trade-off is documented rather than hidden. If strict
  whole-file pre-dispatch validation is required, it needs an explicit design
  decision rather than a silent slowdown.
- Real experimental evidence exists for MSP (MassBank); MGF and SQLite are
  qualified by tests plus a round trip derived from the real MassBank subset,
  not by an independent published MGF/SQLite library.
- The issue sequencing constraint said `#12` (fitted upper-tail null) must land
  before any release containing the reader; releases `1.0.2`/`1.0.3` already
  contain it while production significance was withdrawn instead. This is a
  governance/history discrepancy for the owner, not changed here.

**Overall #2 recommendation:** implementation and acceptance evidence are
substantially complete after the focused fixes, with the bounded-probe
limitation and real-format fixture coverage explicitly recorded.

## Issue #103 — signed embedding scores

### Acceptance evidence

| Criterion | Status | Evidence |
|---|---|---|
| Specified real encoder/library/queries/contexts with recorded versions and provenance | Partly met (one available encoder) | Real DreaMS inference (`DreaMSInferenceEmbedder`, backend `real inference`) on pinned MassBank `2026.03` (SHA-256 verified), seed `20261217`, 200 queries × 800 references = 160,000 pairs. DreaMS commit `dbec3a0…8129`; embedding checkpoint SHA-256 `630ba2e5…12f4` verified; Python 3.11.18 / NumPy 1.25.0 / PyTorch 2.2.1. LSM-MS2 unavailable upstream (#9), so cross-encoder generality remains untested. |
| Signed-score distribution, negative prevalence, query failure and ranking consequences | Met for measured slice | 16.19 % of 160,000 pairs negative; every query had 27–426 negative candidates; current fail-closed contract failed 200/200 fragment-only queries, 23/200 (11.5 %) ion-trap-gated queries and 0/186 generic 5 ppm-gated queries. Top-1/5/10/20 and known-compound outcomes quantified for each alternative. Full measurements and limitations are in `VALIDATION_SIGNED_EMBEDDING_103.md` and result JSON. |
| Compare native signed, clamping, affine rescaling and non-negative backend restriction | Met | Native preserves ordering/zero; clamp creates 25,903 ties at zero and changes full order for every query while preserving top-k sets here; affine preserves ordering/ties but maps raw 0 to 0.5 and changes cutoff meaning; diagnostic non-negative coordinate ablation changes top-5 sets for 70.5 % of queries and loses 5 known-compound top-1 hits. Explicitly labelled as diagnostic ablation, not a new model. |
| Record scientific owner decision and update contract/disclosure/tests | **Open — owner decision required** | No policy adopted; `msmcp.search.similarity.v1` and fail-closed `[0, 1]` behavior unchanged. Report recommends an explicit method-specific signed contract for embedding methods (with contract/version and disclosure/tests to follow owner approval), or an explicitly disclosed versioned transformation if `[0, 1]` clients are mandatory; rejects clamping and non-negative rectification. README and `SCIENTIFIC_VALIDATION.md` now point to the measurement without changing contract. |

**Overall #103 recommendation:** scientific measurement supports an
**owner-approved signed embedding contract** as least distorting; record the
decision before changing production code. Issue remains open for the owner
decision, not because the measurement is missing.

## Issue #9 — LSM-MS2 real inference readiness

### Upstream checks (2026-12-17)

- Upstream repository `matterworksbio/LSM1-MS2` at `main`
  (`38e3410ab0bc6e5657a0172e1c18a3577f489317`, last push 2024-05-28) is still
  described as "LSM1-MS2 code for peer review".
- **No public weights:** repository tree has 20 files: `environment.yml` and
  research training/evaluation scripts/notebooks only; no `.pt`, `.pth`,
  `.ckpt`, `.bin`, `.safetensors` or `.h5` weight files, no releases or tags.
  Checkpoint paths in code are placeholders (`path_to_pretrained_lsm.ckpt`,
  `path_to_pretrained_lsm_checkpoint`, empty string, etc.).
- **No license:** GitHub API `license` is `null`, repository has no LICENSE or
  COPYING file; redistribution/inference-use terms are not established.
- **No packaged inference interface:** code is PyTorch Lightning training/eval
  scripts; it does not expose the `encode(mz, intensity, precursor_mz)` callable
  contract expected by MSMCP's bring-your-own-checkpoint adapter. The single
  fork and the organisation have no successor repository/model card; Hugging
  Face searches for `LSM-MS2`/`LSM1-MS2` and the `matterworksbio` author returned
  no models; Zenodo search returned no LSM-MS2 weights record.
- **Legacy dependency environment:** `environment.yml` is a Linux-64 conda
  freeze with Python 3.9.17, NumPy 1.23.5, PyTorch 2.0.1 (CUDA 11.8 build),
  PyTorch Lightning 2.0.7, and many pinned research dependencies; it is not a
  maintained cross-platform inference package and cannot be assumed compatible
  with MSMCP's Python 3.13 runtime without adaptation.

### Acceptance status

| Criterion | Status | Evidence |
|---|---|---|
| `lsm-ms2` works without user checkpoint once public weights exist | **Not met — blocked upstream** | No public checkpoint/weights or licensed inference release exists; workstream stopped per instruction. No mock inference substituted. |
| Missing/unavailable weights fail with `EmbeddingBackendUnavailable` and instructions | Met (existing behavior verified) | `tests/test_embeddings.py` LSM resolution/checkpoint tests pass; `LSMMS2InferenceEmbedder.check_available` raises actionable error without `MSMCP_LSM_MS2_CKPT`. |
| Unsafe-pickle opt-in remains required | Met (existing behavior verified) | Existing `tests/test_embeddings.py` pins `weights_only=True` default and `MSMCP_LSM_MS2_ALLOW_UNSAFE=1` requirement. |
| README/ARCHITECTURE model-adapter limitations updated | Met (already states upstream blocker) | Existing docs state LSM-MS2 awaits public weights and keep bring-your-own path; this assessment records the refreshed upstream evidence. |

**Overall #9 recommendation:** **blocked upstream; stop workstream.** Revisit
only if a public, licensed LSM-MS2 checkpoint with a documented inference
interface appears. Offline runtime operation and existing statistical
significance restrictions are unchanged.

## Reproduction evidence used for this assessment

- `uv run pytest tests/test_library.py tests/test_library_format_parity.py tests/test_mgf.py -q`
  — **145 passed** after #2 fixes (includes the new regression tests).
- Local gates before assessment: #145 `make lint` pass, `make test` **1609
  passed, 19 skipped, 1 deselected**, `make eval` **119/120, 1 expected DreaMS
  skip, PASSED**; #146 `make lint` pass, `make test` **1603 passed, 19 skipped,
  1 deselected**, `make eval` **119/120, 1 expected DreaMS skip, PASSED**.
- Ad-hoc audit script under the #2 worktree:
  - real MassBank MSP: 139,006 spectra, digest matches pinned SHA-256;
  - 1,000-spectrum MassBank SQLite rebuild: exact field/peak round trip,
    deterministic ordering, digest reported;
  - 100-spectrum derived MGF: all `INCHIKEY` headers preserved, formula and
    name preserved, generic eligibility `matched`;
  - tracked SQLite `_connect`: connection remained open before fix and is
    closed after `describe()`, early generator `close()`, and full iteration
    after fix.
- Issue #103 harness:
  ```sh
  PYTHONPATH=<worktree>/src <dreams-env>/bin/python \
    validation/signed_embedding_scores_103.py \
    --data /path/to/MassBank_NISTformat.msp \
    --out validation/massbank-2026.03-signed-embedding-103.json
  ```
  Real inference, checkpoint hashes verified; full result in the #103 PR.
- `git clone --depth 1 https://github.com/matterworksbio/LSM1-MS2.git`,
  GitHub API, Hugging Face API/search and Zenodo API checks as listed above.
- Full repository gate (`make lint`, `make test`, `make eval`) is run on each
  focused PR; see each PR for the exact head SHA and hosted gate result.
