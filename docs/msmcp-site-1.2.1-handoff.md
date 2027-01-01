# msmcp-site synchronization handoff — MSMCP 1.2.1

Prepared 2026-12-31, reconciled 2027-01-01 for the separate `msmcp-site`
repository. No site file was edited, committed, deployed or published by this
work; the site is owned by its separate agent and was read only. `1.2.0`
publication was withheld and is superseded by the corrective `1.2.1` release.

## Current site state (verified read-only 2027-01-01)

- `janusson/msmcp-site` `origin/main` is
  `86075d1cfab45c7ec68ee5f34510097ed8883bf6` (2026-12-31, local-first CI policy,
  after merged site consolidation and dependency work), still synced to
  published MSMCP `1.1.0`; there are no open site PRs.
- `src/data/msmcp.mjs` pins `RELEASE.version = "1.1.0"`, commit
  `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, taggedAt `2026-12-17`. Its
  embedding description around the `search_library` tool entry accurately says
  a negative learned cosine is outside the current `[0, 1]` contract and fails
  closed; that matches published `1.1.0`, not the verified-but-unpublished
  `1.2.1` release. Live <https://msmcp.dev> returned HTTP 200 (last modified
  2026-12-31T18:49:28 GMT) and mentions only `1.1.0`; it does not claim
  `1.2.0` or `1.2.1`, so there is no mismatch with the latest published
  release.
- Preserved local site branches include `fix/trust-and-packaging` and the stale
  `release-sync/msmcp-1.2.0-candidate` at `0a05812` (prepared for the withheld
  `1.2.0` release); do not deploy or overwrite them. Any future sync must target
  published `1.2.1`, never `1.2.0`.
- The site's earlier local checks on `a6b085b` passed (`make all`,
  `make check-upstream`, `make check-links`); they were not rerun by this MSMCP
  handoff and must be rerun from the exact tagged `1.2.1` upstream checkout as
  part of site-owned verification. Hosted Pages deployment and maintenance are
  defined in the site's own `AGENTS.md`; do not disable them.

## Decision now

**No site change is required before MSMCP 1.2.1 is published.** The site's
source-of-truth rule is the latest publicly verified release. Keep the current
`1.1.0` public claims and install pins until the owner approves and publishes
`1.2.1` (the existing `1.2.0` tag at `dc91e64` omits the endpoint correction,
was never published and is superseded), PyPI serves `msmcp==1.2.1`, and the
published artifacts are verified.

## Follow-up after owner-approved 1.2.1 publication

1. Pin the **actually published** `1.2.1` tag/commit/date in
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
   `validation`, `security`) to the values above. State that `1.2.0` was
   withheld and superseded by `1.2.1`.
5. Run site verification from the exact tagged upstream checkout: `make all`,
   `make check-upstream`, `make check-links` and `make audit`, then review and
   deploy through the site's normal owner workflow. Deployment remains a
   separate owner action.
6. Maintenance transition: after the sync, keep the site aligned to published
   releases only. MSMCP is maintenance-only; do not add research portals, new
   infrastructure, analytics/JavaScript or speculative feature docs. Optional
   DreaMS/LSM-MS2 claims must state that weights/checkpoints are user-supplied
   and that mock values used in upstream qualification are test/dev-only.
