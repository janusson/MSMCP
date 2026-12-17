# Deployment handoff — issue #19 (MSMCP 1.0.4)

**Status:** release/tag, PyPI artifacts and manifest validation are complete.
The **only remaining action** is owner-executed interactive GitHub
authorization and publication of the already-released `server.json` to the
official MCP Registry. Do not create another package release, tag, or container
image for this step.

## Verified release facts

- Published source tree: annotated tag `1.0.4` → commit
  `106e5ca19fdd5b8113d0cf520ba449e78888e803` (not unreleased `main`).
- GitHub Release: `MSMCP 1.0.4` published `2026-12-17T19:19:46Z`.
- PyPI: `msmcp==1.0.4` (`wheel` SHA-256
  `249c1247dd7f2b2cd6bcd614e03eebe5dd3fee2e3a70db10906e6f31f681aef7`;
  `sdist` SHA-256
  `11d0cc895450def4501bb678f7fe6c0a5ec2a52a1a01338a8e233973c9743fde`).
- Manifest validation on tag `1.0.4`: authoritative schema valid; official
  `/v0/validate` `{"valid": true, "issues": []}`; `mcp-publisher validate`
  valid; PyPI README contains `mcp-name: io.github.janusson/msmcp`.
- Public registry lookup: **no entry yet** (`/v0.1/servers?search=...` count 0;
  direct lookup 404).
- Existing local `mcp-publisher` binary checked: official registry release
  `v1.8.35` (macOS arm64 asset SHA-256
  `d4885a9d0506b1c11638d510b7e789e7dbf8b3f8315fc0d066f7ee8cbeeb95ea`). Use an
  official binary on `PATH`; no credentials are needed until the owner runs the
  interactive login.

## Exact owner action

Run from a checkout/worktree containing the **released `server.json`** (tag
`1.0.4`, commit `106e5ca`), for example create a temporary worktree:

```bash
git -C <repo> worktree add --detach /tmp/msmcp-release-1.0.4 1.0.4
cd /tmp/msmcp-release-1.0.4
```

1. Install `mcp-publisher` using the official registry commands (macOS/Linux
   binary or Homebrew):

   ```bash
   curl -L "https://github.com/modelcontextprotocol/registry/releases/latest/download/mcp-publisher_$(uname -s | tr '[:upper:]' '[:lower:]')_$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/').tar.gz" | tar xz mcp-publisher && sudo mv mcp-publisher /usr/local/bin/
   # or: brew install mcp-publisher
   mcp-publisher validate server.json
   ```

   Expected: `✅ server.json is valid`. Optional independent checks (already
   passed by the preparer):

   ```bash
   uv run --no-sync python validation/registry_manifest.py --official-validate
   ```

2. Run the **interactive device flow** as the owner. Do not pass a `gh` OAuth
   token via `--token` or `MCP_GITHUB_TOKEN`; those are not accepted by the
   registry and must not be requested/persisted:

   ```bash
   mcp-publisher login github
   # Visit https://github.com/login/device, enter the printed code, authorize.
   ```

3. Publish the released manifest:

   ```bash
   mcp-publisher publish server.json
   ```

   Expected: `✓ Successfully published` and
   `✓ Server io.github.janusson/msmcp version 1.0.4`.

4. Verify the public entry independently (no auth required):

   ```bash
   curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.janusson%2Fmsmcp"
   ```

   Confirm `metadata.count == 1`, server `name == "io.github.janusson/msmcp"`,
   `version == "1.0.4"`, PyPI package `msmcp` `1.0.4`, transport `stdio`,
   `runtimeHint: "uvx"`, and official metadata `status: "active"` / latest.
   A direct GET of the encoded server name/version should return 200 rather than
   404.

5. Only after the public entry is verified: record the registry URL/status on
   issue #19 and close it (owner action). No code change, version bump, tag,
   GitHub Release, PyPI upload, or OCI image is needed. If authentication cannot
   be completed interactively, stop here; do not delegate credentials or bypass
   the login boundary.

## Do not do / preserved boundaries

- Do not use unreleased `origin/main` (`a56ae15`, post-tag acquisition-context
  changes but still declaring 1.0.4) as the 1.0.4 source; use tag `1.0.4` or the
  released sdist/wheel.
- Do not rebuild/re-publish 1.0.4 to repeat completed qualification; fix only a
  future version if metadata improvements (e.g. license/classifiers) are wanted.
- Do not publish an OCI/container image or add an OCI package to `server.json`:
  the previously approved deferral stands; the existing `Dockerfile` remains an
  optional local starting point only.
- Do not commit credentials, tokens, or the publisher's auth cache.

See [`distribution.md`](distribution.md) for full artifact, schema, install,
offline and compatibility evidence.
