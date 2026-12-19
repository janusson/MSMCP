# MSMCP 1.2.0 release candidate — qualification record

Status: **release candidate prepared locally; not tagged, pushed, published or
deployed.** Baseline is `origin/main` `ef7efd1952cda40be3345bb36221ffdc46c4992f`
(`1.1.0` released at `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`). This branch is
the smallest consolidation of the owner-approved post-1.1.0 dispositions; it
does not adopt experimental work beyond the decisions recorded below.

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

See the final report for exact commands and outcomes; local gate results,
package build/fresh-install checks, stdio end-to-end tool qualification, numerical
spot checks and any unrun checks are recorded there. Local verification on this
host is not hosted CI; no CI, tag, release, registry publication or deployment
is triggered by this branch.
