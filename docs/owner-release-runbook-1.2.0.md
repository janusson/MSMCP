# Owner runbook — MSMCP 1.2.0

> **Historical record — withheld, superseded.** Publication of `1.2.0` was
> withheld by owner decision and the corrective release is `1.2.1`. Use
> [`owner-release-runbook-1.2.1.md`](owner-release-runbook-1.2.1.md) for the
> active release procedure. Do not publish the `1.2.0` tag at `dc91e64`.
> Branch and tag-review status below describes the 2026-12-30 state: the
> endpoint correction was subsequently merged via PR #166 at `c85962c` into
> the superseding `1.2.1` release.

This runbook covers the locally qualified 1.2.0 candidate. Nothing here
authorizes a tag, package publication, Registry publication, or website
deployment; each remains an explicit owner decision.

## Existing tag conflict — resolve before publication

As of 2026-12-30, an owner-created, unsigned annotated tag `1.2.0` (tag object
`2d5ffc3609a216f7b590dc23f1221984cf7e5d17`) exists on `origin` at baseline
`dc91e64452e6e1c7bb712e08b9ea25d9592f5326`, which does **not** contain the
endpoint correction. Pushing it triggered Publish run
[`52594704420`](https://github.com/janusson/MSMCP/actions/runs/52594704420):
`gate and build` passed, but the run completed as **cancelled** on 2026-12-30
without uploading to PyPI. No pending deployment remains; PyPI and GitHub
Releases still have no `1.2.0` release.

**Publication remains on HOLD.** An owner must decide how to handle the existing
tag before publication. Deleting or moving a remote tag is a destructive owner
action; do not overwrite a tag from automation. Inspect with:

```bash
gh run view 52594704420 -R janusson/MSMCP
gh api repos/janusson/MSMCP/actions/runs/52594704420/pending_deployments
```

Confirm the cancelled run and pending-deployment state, then continue only with
an approved tag naming the exact qualified release commit.

## Review and merge

The 1.2.0 consolidation and documentation corrections are on `main` through
`dc91e64452e6e1c7bb712e08b9ea25d9592f5326` (PR #159 at `f4a9c3b`, followed by
#160, #161, #162 and #164). Hosted CI on `dc91e64` passed `gate` and
`container` (run 52425919851).

1. Review the focused local branch `fix/compute-cosine-embedding-roundoff`
   (code commit `9e31b9d020aa9cd6fea96cf7522ed8858109da21` replayed onto
   `dc91e64`), which corrects signed-embedding endpoint round-off; evidence is
   in `RELEASE_READINESS.md` and `docs/release-1.2.0-candidate.md`.
2. Confirm the signed-embedding endpoint behaviour: embedding scores remain raw
   signed cosines in `[-1, 1]`; only float64 round-off within `1e-12` of `-1`
   or `+1` is snapped to the endpoint; non-finite and genuine out-of-range
   scores still fail closed; classical `[0, 1]` validation is unchanged. Confirm
   the client compatibility note in `docs/upgrading.md` is acceptable.
3. Do not include open dependency PR #165 in the release: its `pynumpress
   0.2.0` update conflicts with the qualified `pynumpress==0.1.5` contract
   (PR #163 was also closed unmerged).
4. Push/open the fix branch as a PR only when authorized. Require hosted CI
   `gate` and `container` to pass on the exact review head and on the exact
   `main` commit used for release; if the GitHub Actions billing lock recurs,
   resolve it rather than disabling safeguards.

## Optional 1.2.0 release

Only after separately approving a release and confirming successful hosted CI
on the exact release commit:

1. Only after the existing tag conflict is resolved by the owner, create the
   version tag on the exact approved `main` commit and use
   the repository's trusted-publishing workflow. Confirm the release commit
   contains `1.2.0` in `pyproject.toml`, `uv.lock`, `CITATION.cff`, and
   `server.json`, and that the existing `1.2.0` tag does not point elsewhere.
   Build and retain the sdist/wheel hashes.
2. Verify the published package version and artifacts on PyPI. Install the
   published wheel in a clean Python 3.13+ environment and run the installed
   MCP qualification harnesses from a checkout of the exact release tag:

   ```bash
   python validation/installed_mcp_qualification.py \
     --server-command <FRESH_VENV>/bin/msmcp
   python validation/release_qualification_client.py \
     --server-command <FRESH_VENV>/bin/msmcp
   uv run --no-sync python validation/registry_manifest.py
   ```

   On Windows, use the venv's `Scripts/msmcp.exe`. Confirm server version
   `1.2.0`, all 16 tools, schema/error behavior, and stdio workflows.

## MCP Registry (separate owner action)

Only after PyPI contains `msmcp==1.2.0`, use a clean detached checkout of the
approved release tag. Validate `server.json`, then complete the interactive
owner publication steps in `docs/registry-publication-1.2.0.md`:

```bash
mcp-publisher login github
mcp-publisher validate server.json
mcp-publisher publish
```

Verify the public Registry entry names `io.github.janusson/msmcp` version
`1.2.0` and the PyPI package `msmcp==1.2.0`. Do not paste or persist
credentials; do not publish an OCI image.

## Closeout

- Update the site only after the package is publicly released, following
  `docs/msmcp-site-1.2.0-handoff.md`; deployment remains a separate approval.
  Keep the site's published `1.1.0` claims until the qualified `1.2.0` tag and
  published artifacts are verified.
- Reconcile issues #2 and #103 after publication (their implementation is in
  this candidate but they were not closed by the pre-release work). Keep
  scientific-validation issues #12, #17, #51 and #59 open while independent
  evidence is missing. #7, #9 and #10 remain upstream blockers; #19 remains an
  owner Registry action. Keep #152 deferred unless the owner explicitly decides
  otherwise. PRs #154–#158 were integrated through `f4a9c3b`; close #66 only if
  the owner agrees it is superseded.
- Leave existing branches and worktrees in place unless their cleanup is
  separately authorized. After this closeout, MSMCP remains maintenance-only:
  no new feature or research campaign is opened without explicit owner
  approval.
