# MSMCP 1.2.0 release candidate — qualification record

> **Historical record — withheld, superseded by 1.2.1.** The `1.2.0` tag at
> `dc91e64` was never published (Publish run `52594704420` was cancelled before
> the PyPI upload). Owner decision withheld `1.2.0` publication; the corrective
> release candidate is `1.2.1`
> ([`release-1.2.1-candidate.md`](release-1.2.1-candidate.md)). The evidence
> below is preserved as the withheld `1.2.0` candidate record and is not a
> publication claim. Branch status below describes the 2026-12-30 state: the
> endpoint correction was subsequently merged via PR #166 at `c85962c`, the
> qualified `pynumpress==0.1.5` dependency pin via PR #165 at `af0f2b0`, and
> documentation reconciliation via PR #169 at `34fa38e`.

Status (2026-12-30): **baseline metadata on `main`; endpoint correction
prepared on a local branch; publication on hold.** An owner-created, unsigned
annotated tag `1.2.0` (tag object
`2d5ffc3609a216f7b590dc23f1221984cf7e5d17`) points to baseline `dc91e64` and
therefore does **not** contain the endpoint correction; the tag-triggered
publish run `52594704420` passed `gate and build` and is waiting for required
owner approval before PyPI upload. PyPI and GitHub Releases still have no
`1.2.0` release, and the 1.2.0 Registry entry is absent. The consolidation
started from `ef7efd1952cda40be3345bb36221ffdc46c4992f` (`1.1.0` was released
at `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`) and was merged as `f4a9c3b`.
Later commits on `main` make invalid embedding scores fail closed in
`compute_cosine` (#160), shorten the agent instructions (#161), update the
locked `numcodecs` (#162) and correct stale release wording (#164 at
`dc91e64452e6e1c7bb712e08b9ea25d9592f5326`). The signed-embedding endpoint
round-off correction is prepared on `fix/compute-cosine-embedding-roundoff`
(code commit `9e31b9d020aa9cd6fea96cf7522ed8858109da21`, replayed onto
`dc91e64`); it is not merged to `main`, tagged or published. Open dependency
PR #165 is not part of the candidate. No experimental work beyond the
decisions recorded below is adopted.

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
- #19 MCP Registry: 1.2.0 candidate manifest prepared; publication requires
  owner interactive login after owner-approved PyPI publication. No OCI image.

## Maintenance-only transition

After this candidate, accepted work is restricted to confirmed correctness
defects, security issues, dependency/MCP compatibility, material usability
problems and scientifically justified analytical corrections. There are no
recurring research assignments or speculative feature branches. New research
requires an explicit owner decision and independent data/qualification, and
publication of tags/PyPI/GitHub/Registry/site changes requires explicit owner
approval.

## Verification summary

Run on 2026-12-28 on Linux with Python 3.13.18 and the locked dependencies for
the `dc91e64` main candidate. The exact release commit, hosted CI runs and
artifact hashes are recorded with the release decision, because this file is
part of the source distribution.

| Check | Result |
|---|---|
| `ruff format --check`, `ruff check`, `mypy`, `basedpyright` | clean |
| `pytest` with the `dev` extra | 1,797 passed, 22 skipped |
| `pytest tests/test_eval_notebook.py -m eval` | 1 passed |
| Wheel and sdist, each installed in a clean environment | installed; `validation/installed_mcp_qualification.py` passed, 16 tools |

The endpoint correction branch was requalified locally on 2026-12-29 on macOS
arm64 with Python 3.13.18 and the locked dependencies; results, artifact
hashes and limitations are recorded in `RELEASE_READINESS.md`. Hosted CI
passed on `dc91e64` (`gate` and `container`), but it has not run on the
endpoint branch and must pass on the exact final release commit after owner
review and merge.

### Skipped tests in the default run

| Count | Reason | Coverage |
|---|---|---|
| 18 | `imaging` extra absent (imzML) | passed separately with the extra installed |
| 1 | `chem` extra absent (RDKit SMILES) | passed separately with the extra installed |
| 1 | SciPy absent (Spearman comparison against SciPy) | not run; SciPy is not a declared dependency |
| 1 | Windows path semantics | not run; no Windows qualification is claimed |
| 1 | File-mode refusal, bypassed when running as root | runs only for a non-root user |

Hosted CI installs only the `dev` extra, so it skips the imaging, chemistry, SciPy
and Windows tests too. The `ml` extra and real DreaMS or LSM-MS2 inference are not
covered by any of these runs. Passing software tests is not analytical validation;
see [`SCIENTIFIC_VALIDATION.md`](../SCIENTIFIC_VALIDATION.md).
