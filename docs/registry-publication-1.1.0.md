# Official MCP Registry publication — MSMCP 1.1.0 (owner action)

**Status:** `msmcp 1.1.0` is published on PyPI and GitHub Release from annotated
tag `1.1.0` (commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`). The released
`server.json` is schema-valid (local schema, official `POST /v0/validate`, and
`mcp-publisher validate`), and the PyPI 1.1.0 description contains
`mcp-name: io.github.janusson/msmcp`. The public registry entry is **absent**
(`GET /v0.1/servers?search=io.github.janusson%2Fmsmcp` returns `count: 0`).
Only the owner can complete the interactive GitHub device-flow authorization
and publish the entry.

Do not request, paste, commit or persist any credentials or use a `gh` token as
a registry token.

## Prerequisites

Use an official `mcp-publisher` binary on `PATH` and a checkout of tag `1.1.0`
(never an unrelated branch):

```bash
git -C /Users/ericjanusson/Programming/msmcp worktree add --detach /tmp/msmcp-release-1.1.0 1.1.0
cd /tmp/msmcp-release-1.1.0
git rev-parse HEAD   # must print 4f5a89eb5cbcf9400c8c194c76158c62c77f40fa
mcp-publisher validate server.json
```

Expected: `server.json` is valid for `io.github.janusson/msmcp` version `1.1.0`,
PyPI package `msmcp==1.1.0`, stdio transport, `runtimeHint: "uvx"`.

## Owner interactive publication

1. Authenticate with the interactive GitHub device flow:

   ```bash
   mcp-publisher login github
   ```

   Open <https://github.com/login/device> when prompted, enter the printed code,
   and authorize the official registry publisher as account `janusson`.

2. Publish the released manifest from the tag `1.1.0` checkout:

   ```bash
   mcp-publisher publish
   ```

   (If this installed publisher requires an explicit manifest argument, use
   `mcp-publisher publish server.json`.) Expected: success for server
   `io.github.janusson/msmcp`, version `1.1.0`.

3. Verify independently without authentication:

   ```bash
   curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.janusson%2Fmsmcp"
   ```

   Confirm `metadata.count == 1`, server `name == "io.github.janusson/msmcp"`,
   `version == "1.1.0"`, PyPI package `msmcp` version `1.1.0`, stdio transport,
   `runtimeHint: "uvx"`, and active/latest official metadata. A direct lookup
   of the encoded server name/version should return HTTP 200, not 404.

4. Only after the public entry is verified, record the registry URL/status on
   issue #19 and close that issue. Do not re-release 1.1.0, create a new tag,
   upload a new PyPI distribution, or publish an OCI image for this step.
   OCI publication remains intentionally deferred; `server.json` advertises
   only the PyPI package.

If authentication cannot be completed interactively, stop here; do not
delegate credentials or bypass the login boundary.
