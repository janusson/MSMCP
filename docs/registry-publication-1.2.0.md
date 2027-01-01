# Official MCP Registry publication — MSMCP 1.2.0 candidate (owner action)

> **Historical record — withheld, superseded.** `1.2.0` was never published and
> is superseded by `1.2.1`. Use
> [`registry-publication-1.2.1.md`](registry-publication-1.2.1.md) for the
> active registry publication procedure; do not publish a `1.2.0` manifest.
> Branch and publish-run status below describes the 2026-12-30 state: the
> endpoint correction was subsequently merged via PR #166 at `c85962c` into
> the superseding `1.2.1` release.

**Status (2026-12-30):** 1.2.0 metadata is on `main` (`dc91e64`), and the
embedding cosine endpoint round-off correction is prepared on the local
`fix/compute-cosine-embedding-roundoff` branch for owner review. An
owner-created, unsigned annotated tag `1.2.0` exists at baseline `dc91e64`
(without the correction); its publish run `52594704420` passed `gate and
build` and is waiting for required owner approval before upload. It is **not**
published to PyPI/GitHub or registered, and the public MCP Registry entry is
still absent. Do not approve that upload or publish a manifest whose package
version is not yet on PyPI. This document prepares the owner-side steps only;
it requests, stores and uses no credentials.

## Prerequisites

1. Resolve the existing `1.2.0` tag and pending publish run by explicit owner
   decision; do not overwrite or reuse the tag for a different commit. After
   the qualified correction is integrated, approve and tag the exact qualified
   1.2.0 commit on `main`, and publish it to PyPI through the normal
   trusted-publishing workflow. Confirm `msmcp==1.2.0` is on PyPI, then check
   out the exact qualified tag in a clean detached worktree (never an unrelated
   branch).
2. Validate the released manifest (the version in `server.json` must equal the
   published PyPI version and the tag):

   ```bash
   git -C <REPO_ROOT> worktree add --detach /tmp/msmcp-release-1.2.0 1.2.0
   cd /tmp/msmcp-release-1.2.0
   mcp-publisher validate server.json
   uv run --no-sync python validation/registry_manifest.py
   ```

   Expected: `io.github.janusson/msmcp`, version/packages version `1.2.0`,
   PyPI package `msmcp`, `runtimeHint: "uvx"`, stdio transport, optional
   `MSMCP_ALLOWED_ROOT`.

## Owner interactive publication

1. Authenticate interactively:

   ```bash
   mcp-publisher login github
   ```

   Open <https://github.com/login/device> and authorize account `janusson`.
2. From the released tag checkout:

   ```bash
   mcp-publisher publish
   ```

3. Verify independently without authentication:

   ```bash
   curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.janusson%2Fmsmcp"
   ```

   Confirm the entry names `io.github.janusson/msmcp` at version `1.2.0`, the
   PyPI package `msmcp` `1.2.0`, stdio transport and `runtimeHint: "uvx"`.
4. Record the verified URL/status on issue #19 and close it. Do not create a
   new tag/PyPI upload or publish an OCI image for this step; OCI publication
   remains deferred (the manifest advertises only the PyPI package).

If interactive authentication cannot be completed, stop and report it; do not
delegate credentials or bypass the login boundary.
