# Official MCP Registry publication — MSMCP 1.2.1 (owner action)

**Status (reconciled 2027-01-01):** `1.2.1` corrective release source is
verified at baseline `main` `34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce`
(PR #166 `c85962c`, PR #165 `af0f2b0`, PR #169 `34fa38e`) with package,
`uv.lock`, `CITATION.cff` and `server.json` metadata at `1.2.1`; hosted CI run
`53034324785` passed `gate` and `container` on that baseline. A docs-only
reconciliation commit follows and must pass hosted CI on the final `main`
commit before tagging. `1.2.0`
publication was withheld and is superseded by `1.2.1`; the existing `1.2.0`
tag at `dc91e64` (without the endpoint correction) is preserved unchanged and
must not be published or reused. Verified live: PyPI and GitHub Releases latest
is `1.1.0` (no `1.2.0`/`1.2.1`), there is no remote `1.2.1` tag, and the public
MCP Registry lookup for `io.github.janusson/msmcp` returns `count: 0` (no entry
at any version, including published `1.1.0`). Do not publish a manifest whose
package version is not yet on PyPI. This document prepares the owner-side steps
only; it requests, stores and uses no credentials.

## Prerequisites

1. Publish `1.2.1` only after explicit owner approval of the final `main`
   commit descending from baseline `34fa38e` (confirm hosted `gate` and
   `container` passed on that exact final commit). Create a new annotated tag
   `1.2.1` on that exact final commit on `main` (never modify or delete
   `1.2.0`), and publish it to PyPI through the normal trusted-publishing
   workflow. Confirm `msmcp==1.2.1` is on PyPI, then check
   out the exact published `1.2.1` tag in a clean detached worktree (never a
   replaced/unrelated branch and never the `1.2.0` tag).
2. Validate the released manifest (the version in `server.json` must equal the
   published PyPI version and the tag):

   ```bash
   git -C <REPO_ROOT> worktree add --detach /tmp/msmcp-release-1.2.1 1.2.1
   cd /tmp/msmcp-release-1.2.1
   mcp-publisher validate server.json
   uv run --no-sync python validation/registry_manifest.py
   ```

   Expected: `io.github.janusson/msmcp`, version/packages version `1.2.1`,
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

   Confirm the entry names `io.github.janusson/msmcp` at version `1.2.1`, the
   PyPI package `msmcp` `1.2.1`, stdio transport and `runtimeHint: "uvx"`.
4. Record the verified URL/status on issue #19 and close it. Do not create a
   new tag/PyPI upload or publish an OCI image for this step; OCI publication
   remains deferred (the manifest advertises only the PyPI package).

If interactive authentication cannot be completed, stop and report it; do not
delegate credentials or bypass the login boundary.
