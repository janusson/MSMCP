# MSMCP 1.2.0 release candidate — qualification record

Status (2026-12-28): **integrated on `main`; not tagged, published or deployed.**
The consolidation started from `ef7efd1952cda40be3345bb36221ffdc46c4992f`
(`1.1.0` was released at `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`) and was
merged as `f4a9c3b`. Later commits on `main` make invalid embedding scores fail
closed in `compute_cosine` (#160), shorten the agent instructions (#161), update
the locked `numcodecs` (#162) and correct stale release wording. No experimental
work beyond the decisions recorded below is adopted.

## Scope of the candidate

- **#103 signed embedding contract (owner adopted):** embedding methods report
  the raw signed cosine in `[-1, 1]` under
  `msmcp.search.similarity.embedding.signed.v1`; classical similarity stays
  `[0, 1]` under `msmcp.search.similarity.v1`. Reports/provenance name the
  contract; non-finite/out-of-range scores fail closed; no clamping or
  rescaling. See `VALIDATION_SIGNED_EMBEDDING_103.md` and
  `docs/science/similarity-contracts-103.md`.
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

Run on 2026-12-28 on Linux with Python 3.13.18 and the locked dependencies. The
exact release commit, hosted CI runs and artifact hashes are recorded with the
release decision, because this file is part of the source distribution.

| Check | Result |
|---|---|
| `ruff format --check`, `ruff check`, `mypy`, `basedpyright` | clean |
| `pytest` with the `dev` extra | 1,797 passed, 22 skipped |
| `pytest tests/test_eval_notebook.py -m eval` | 1 passed |
| Wheel and sdist, each installed in a clean environment | installed; `validation/installed_mcp_qualification.py` passed, 16 tools |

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
