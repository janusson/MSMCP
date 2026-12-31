# MSMCP 1.2.1 corrective release candidate — qualification record

Status (2026-12-31): **corrective candidate on
`fix/compute-cosine-embedding-roundoff` (based on `dc91e64`); local
qualification passed; integration PR and publication on HOLD for owner
decision.** `1.2.0` publication was withheld and is superseded by `1.2.1`. An
owner-created, unsigned annotated tag `1.2.0` (tag object
`2d5ffc3609a216f7b590dc23f1221984cf7e5d17`) at baseline `dc91e64` is preserved
unchanged; it predates and omits the endpoint correction. Its publish run
`52594704420` passed `gate and build` and completed **cancelled** on 2026-12-30
without uploading to PyPI; no pending deployment remains. PyPI and GitHub
Releases have no `1.2.0` release, the `1.2.0` Registry entry is absent, and
`1.1.0` remains the latest published release (tag `1.1.0` at
`4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, published 2026-12-17).

The consolidation started from `ef7efd1952cda40be3345bb36221ffdc46c4992f` and
was merged as `f4a9c3b`. Later commits on `main` make invalid embedding scores
fail closed in `compute_cosine` (#160), shorten the agent instructions (#161),
update the locked `numcodecs` (#162) and correct stale release wording (#164 at
`dc91e64452e6e1c7bb712e08b9ea25d9592f5326`). The endpoint correction was
merged via PR #166 at `c85962c`; it is not tagged or published. Dependency PR
#165 was merged separately at `af0f2b0` with the qualified `pynumpress==0.1.5`
pin retained.

## Scope of the candidate

- **#103 signed embedding contract (owner adopted):** embedding methods report
  the raw signed cosine in `[-1, 1]` under
  `msmcp.search.similarity.embedding.signed.v1`; classical similarity stays
  `[0, 1]` under `msmcp.search.similarity.v1`. Reports/provenance name the
  contract; non-finite or genuinely out-of-range scores fail closed, while
  only float64 round-off within `1e-12` of `-1` or `+1` is snapped to the
  endpoint; no semantic clamping or rescaling, and classical validation remains
  exact. See `VALIDATION_SIGNED_EMBEDDING_103.md` and
  `docs/science/similarity-contracts-103.md`.
- **Embedding cosine endpoint round-off correction:** valid embedding
  self-matches and anti-parallel pairs could compute as
  `±1.0000000000000002` and fail the signed-contract guard (for example
  `compute_cosine(scoring_method="dreams")` on an identical spectrum returning
  a structured `EXECUTION_FAILED`). The shared cosine helper now uses the
  stable unit-vector identity at both endpoints and the validator snaps only
  bounded float64 round-off. Regression tests cover self-match, near-boundary
  positive/negative scores, genuine violations, non-finite outputs, library
  search and unchanged classical scoring.
- **#2 library validation receipts (owner selected cached + optional strict):**
  `search_library` defaults to content-bound receipt reuse with the existing
  first-record probe on a miss; `MSMCP_LIBRARY_VALIDATION_MODE=strict` performs
  full pre-dispatch parsing off the event loop, fails with typed errors (no raw
  cache `FileExistsError`/`PermissionError`), and treats receipt-cache write
  failures as non-fatal. Post-scan content recheck catches endpoint mutation.
  See `docs/science/library-validation-receipts-2.md`.
- **Measured library metadata-resolution optimisation:** integrated
  `perf/library-declaration-resolution` (`a85d926`) so repeated MSP header keys
  are normalised through a bounded cache and each record's declarations are
  grouped once. The source branch measured 33.6% lower median search time on a
  fixed synthetic 10,000-spectrum library with unchanged semantics, scores,
  eligibility counts and provenance.
- **Documentation consolidated:** README rewritten around the product and
  usage; upgrade notes in `docs/upgrading.md`; deferred-adoption and decision
  records preserved for #152 (Analytical Data Exchange), #155/#10 (MassFlow
  parity), #156/#59 (matching policy), #157/#103 (signed contract), #158
  (research dispositions/protocols). No production scoring, threshold,
  serialized field or internal identifier was renamed or silently changed; new
  fields are additive.
- **Release metadata:** package, `uv.lock`, `CITATION.cff`, `server.json` and
  `CHANGELOG.md` synchronized at `1.2.1`. The `1.2.0` documents are preserved as
  historical withheld/superseded records; active owner procedures are the
  `1.2.1` runbook, registry and site-handoff documents.

## Explicitly deferred / unchanged

- Analytical Data Exchange (#152): **not adopted** (simplify further; preserve
  experiment branches `experiment/analytical-data-exchange-msmcp` @ `d0fdccb`
  and ChromaMCP `experiment/analytical-data-exchange` @ `212fdff`; use existing
  MCP responses and straightforward JSON).
- #155 MassFlow reader parity: **deferred upstream**; MSMCP keeps its readers,
  no MassFlow runtime dependency.
- #156 matching policy: **current query-order-nearest scoring retained**;
  alternatives deferred to a future versioned scoring revision.
- #158/#12/#51/#17: research-only protocols; no statistical significance/FDR
  claim in production; independent datasets not acquired or committed.
- #7 MCP Tasks, #9 LSM-MS2 weights: **upstream blockers**.
- #19 MCP Registry: `1.2.1` manifest prepared; publication requires owner
  interactive login after owner-approved PyPI `1.2.1` publication. No OCI image.

## Dependency guard — Dependabot limitation

PR #165 was initially observed installing `pynumpress 0.2.0` instead of the
qualified `pynumpress==0.1.5`; the resulting test run had 282 failures reporting
`MissingNumpressDependencyError`. The version guard in `src/msmcp/mzml.py` was
not weakened. The candidate branch `deps/pr165-pynumpress-015` at
`fbc0155af615a96ae6e5c593c3f95f522858d83b` restored the qualified pin and added
a Dependabot version `ignore` rule for `pynumpress` above `0.1.5`; PR #165 was
merged at `af0f2b0` with those fixes. Limitation recorded: in `dependabot-core`,
an explicit version `ignore` also filters security-update candidate versions.
Dependabot alerts remain independent and visible, but a future qualified
`pynumpress` version above `0.1.5` requires fresh qualification and a manual
configuration update. Dependency upgrades and website maintenance remain
separate from this corrective release.

## Maintenance-only transition

After this candidate, accepted work is restricted to confirmed correctness
defects, security issues, dependency/MCP compatibility, material usability
problems and scientifically justified analytical corrections. There are no
recurring research assignments or speculative feature branches. New research
requires an explicit owner decision and independent data/qualification, and
publication of tags/PyPI/GitHub/Registry/site changes requires explicit owner
approval.

## Verification summary

Local requalification on 2026-12-31 on macOS arm64 with Python 3.13.18, `uv`
0.13.12 and the locked `dev` dependencies (`uv sync --extra dev --locked`).
Artifact hashes and build/install results are recorded in
`RELEASE_READINESS.md`, which is excluded from the source distribution; this
file is part of the source distribution and records only non-artifact evidence.

| Check | Result |
|---|---|
| `make lint` (`ruff format --check`, `ruff check`, `mypy`, `basedpyright`) | clean |
| `make test` | 1831 passed, 21 skipped, 1 deselected |
| `make eval` | passed: notebook 121 passed, 0 failed, 1 expected optional real-DreaMS skip |
| `make validate-similarity` | clean skip, rc=0 (`MSMCP_VALIDATION_DATA` unset; nothing downloaded) |
| Wheel and sdist | built deterministically; installed in fresh Python 3.13 venvs; installed-server harnesses passed |

The endpoint correction was also reproduced against tag `1.2.0` in a temporary
extraction: with the mock backends, identical spectra
`[[100.0, 13.7], [117.3, 27.4]]` (`dreams`) and
`[[100.0, 8.0], [117.3, 21.4]]` (`lsm-ms2`) raised
`invalid similarity score 1.0000000000000002`, and a controlled anti-parallel
embedder stub raised `-1.0000000000000002` for both methods. The corrective
branch returns valid `1.0`/`-1.0` endpoints while still rejecting non-finite and
genuinely out-of-range scores. The controlled stub is explicitly labelled
software endpoint evidence, not real-model qualification.

Hosted CI has not run on this branch yet. `gate` and `container` must pass on
the exact integration/merge and release commits after owner authorization.
Real DreaMS/LSM-MS2 inference is not installed or validated on this host; mock
and stub results do not imply scientific model validation.

### Skipped tests in the default run

| Count | Reason | Coverage |
|---|---|---|
| 18 | `imaging` extra absent (imzML) | passed separately with the extra installed |
| 1 | `chem` extra absent (RDKit SMILES) | passed separately with the extra installed |
| 1 | SciPy absent (Spearman comparison against SciPy) | not run; SciPy is not a declared dependency |
| 1 | Windows path semantics | not run; no Windows qualification is claimed |

Hosted CI installs only the `dev` extra, so it skips the imaging, chemistry,
SciPy and Windows tests too. The `ml` extra and real DreaMS or LSM-MS2 inference
are not covered by any of these runs. Passing software tests is not analytical
validation; see [`SCIENTIFIC_VALIDATION.md`](../SCIENTIFIC_VALIDATION.md).
