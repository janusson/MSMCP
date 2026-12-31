# msmcp-site synchronization handoff — MSMCP 1.2.0

> **Historical record — withheld, superseded.** `1.2.0` was never published and
> is superseded by `1.2.1`. Use
> [`msmcp-site-1.2.1-handoff.md`](msmcp-site-1.2.1-handoff.md) for the active
> site synchronization handoff.

Prepared 2026-12-29 for the separate `msmcp-site` repository. No site file was
edited, committed, deployed or published by this work.

## Current site state (inspected 2026-12-29)

- `janusson/msmcp-site` `origin/main` is
  `a6b085b6e67646a1833d2661d68a6a9a4beaf2ec` (PR #41 documentation
  consolidation, after merged PRs #39/#40), synced to published MSMCP `1.1.0`.
- `src/data/msmcp.mjs` pins `RELEASE.version = "1.1.0"`, commit
  `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, taggedAt `2026-12-17`. Its
  embedding description around the `search_library` tool entry accurately says
  a negative learned cosine is outside the current `[0, 1]` contract and fails
  closed; that matches published `1.1.0`, not the unreleased `1.2.0` candidate.
- Open site PRs are dependency bumps #42 (`prettier`) and #44 (`astro`); do not
  overwrite them.
- Local checks on `a6b085b` passed: `make all` (280 build/accessibility/content
  checks across 9 routes), `make check-upstream` (55 checks against pinned
  `1.1.0`) and `make check-links`. `npm audit` reports 3 moderate and 2 high
  advisories in the current tree. Hosted weekly-maintenance run `51848426204`
  did not start any step because the GitHub account was billing-locked; rerun
  it once billing is in good standing rather than changing the workflow.

## Decision now

**No site change is required before MSMCP 1.2.0 is published.** The site's
source-of-truth rule is the latest publicly verified release. Keep the current
`1.1.0` public claims and install pins until the owner resolves the existing
`1.2.0` tag conflict (the current tag at `dc91e64` omits the endpoint
correction and is unpublished), PyPI serves `msmcp==1.2.0`, and the published
artifacts are verified.

## Follow-up after owner-approved 1.2.0 publication

1. Pin the **actually published** `1.2.0` tag/commit/date in
   `src/data/msmcp.mjs` (`RELEASE`), obtained from the published tag (for
   example `git ls-remote --tags` and the tag commit), never from a local
   branch or an unpublished/replaced tag. Update `PINNED_PACKAGE`, commands and
   links derived from `RELEASE`.
2. Update scoring documentation and tool text:
   - embedding scoring (`dreams`, `lsm-ms2`) reports the raw signed cosine in
     `[-1, 1]` under `msmcp.search.similarity.embedding.signed.v1`; negative
     values mean anti-correlation/divergence, not a mismatch verdict, never
     semantically clamped or rescaled, not a probability/confidence/FDR;
   - only a float64 round-off overshoot within `1e-12` of `-1` or `+1` is
     snapped to the endpoint; non-finite and genuinely out-of-range scores
     fail closed;
   - classical scoring remains `msmcp.search.similarity.v1` in `[0, 1]`.
3. Update library-validation documentation:
   - `MSMCP_LIBRARY_VALIDATION_MODE` (`cached` default, `strict` optional
     whole-library pre-dispatch parse) and `MSMCP_LIBRARY_VALIDATION_CACHE`;
   - validation statuses `cached_receipt`, `full_preflight`,
     `first_record_probe`, `synthetic`; non-fatal cache failures and the
     post-scan content recheck caveat;
   - link the published `docs/upgrading.md` and update expected tool
     output/schema values only from actual captured output of the tagged
     release.
4. Update `scripts/check-upstream.mjs` and `scripts/verify-build.mjs` pinned
   expectations and affected pages (`get-started`, `interpretation`, `tools`,
   `validation`, `security`) to the values above.
5. Run site verification from the exact tagged upstream checkout: `make all`,
   `make check-upstream`, `make check-links` and `make audit`, then review and
   deploy through the site's normal owner workflow. Deployment remains a
   separate owner action.
6. Maintenance transition: after the sync, keep the site aligned to published
   releases only. MSMCP is maintenance-only; do not add research portals, new
   infrastructure, analytics/JavaScript or speculative feature docs. Optional
   DreaMS/LSM-MS2 claims must state that weights/checkpoints are user-supplied
   and that mock values used in upstream qualification are test/dev-only.
