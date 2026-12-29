# Owner runbook — MSMCP 1.2.0

This runbook covers the qualified 1.2.0 candidate on `main`. Nothing here
authorizes a tag, package publication, Registry publication, or website
deployment; each remains an explicit owner decision.

## Review and merge

Done: the candidate is merged to `main` (`f4a9c3b`, followed by later fixes and
documentation corrections). Release only from a `main` commit whose hosted CI
`gate` and `container` jobs both passed.

## Optional 1.2.0 release

Only after separately approving a release:

1. From the approved `main` commit, prepare the version tag and release using
   the repository's trusted-publishing workflow. Confirm the release commit
   contains `1.2.0` in `pyproject.toml`, `uv.lock`, `CITATION.cff`, and
   `server.json`. Build and retain the sdist/wheel hashes.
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
- Reconcile PRs #154–#158 as integrated through `f4a9c3b`. Keep #152 deferred
  unless the owner explicitly decides otherwise. Close #66 only if the owner
  agrees it is superseded.
- Leave branches and worktrees in place unless their cleanup is separately
  authorized.
