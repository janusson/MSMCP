# msmcp-site synchronization review — MSMCP 1.2.0 candidate

Prepared 2026-12-19 while consolidating the local, unpublished `1.2.0` release
candidate. This is a review and follow-up handoff for the separate
`msmcp-site` repository; no site file was edited, committed, deployed or
published by this work, and the existing draft PRs were preserved untouched.

## Inspected site state

- `origin/main` is `1241a89` (`Merge pull request #38`, syncing the site to
  MSMCP `1.0.4`); the local `main` checkout is 13 commits behind and clean.
- Draft PR #39 (`feat/adoption-reproducibility` @ `b933b40`, MERGEABLE) syncs
  the site to the published MSMCP `1.1.0` release and adds reproducible
  tutorials, onboarding, verification scripts and fixtures (23 files).
- Draft PR #40 (`feat/clear-concise-docs` @ `8e89479`, stacked on #39,
  MERGEABLE) makes the site copy concise and technical while preserving the
  static, no-JavaScript design.
- Both PRs describe the published `1.1.0` contract accurately: classical
  cosine is `0–1`; embedding scores outside `[0, 1]` currently fail closed.
  That matches `1.1.0`, not the unreleased `1.2.0` candidate.

## Decision now

**No site change is required for the `1.2.0` candidate before it is
approved, tagged and published.** The site's source-of-truth rule is the latest
publicly verified release; updating it to an unpublished local branch would
make the site inaccurate for users installing from PyPI. Do not duplicate or
overwrite the active PR #39/#40 work.

## Follow-up after owner-approved 1.2.0 publication

When `msmcp 1.2.0` is published from an approved tag and the manifest-registry
step is ready, land #39/#40 (or a follow-up on their merged result) and make
only the release-sync changes below:

1. In `src/data/msmcp.mjs`, update `RELEASE` version/commit/date to the
   published `1.2.0` tag (from `git ls-remote --tags`, never a local branch),
   then update tool/validation text:
   - embedding scoring reports the raw signed cosine in `[-1, 1]` under
     `msmcp.search.similarity.embedding.signed.v1`, negative means
     anti-correlation/divergence rather than a mismatch verdict, never clamped
     or rescaled, not a probability/confidence/FDR; classical scoring remains
     `msmcp.search.similarity.v1` in `[0, 1]`;
   - `MSMCP_LIBRARY_VALIDATION_MODE` (`cached` default, `strict` optional
     whole-library pre-dispatch parse) and `MSMCP_LIBRARY_VALIDATION_CACHE`
     are documented with honest validation statuses (`cached_receipt`,
     `full_preflight`, `first_record_probe`, `synthetic`), non-fatal cache
     failures and the post-scan content recheck caveat;
   - link the published `docs/upgrading.md` content and update expected tool
     output/schema values only from actual captured output of the tagged
     release.
2. Update `scripts/check-upstream.mjs`/`scripts/verify-build.mjs` pinned
   expectations and any affected pages (`get-started`, `interpretation`,
   `tools`, `validation`, `security`) to the values above, then run the site's
   own checks from the exact tagged upstream checkout.
3. Keep the existing design and routes; no research portal, new
   infrastructure, analytics/JS, or deployment changes are part of this sync.
   Deployment remains an owner action after review.
