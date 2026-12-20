# Distribution and MCP Registry owner handoff — issue #19

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; released package `msmcp 1.1.0`
(tag `1.1.0`, release commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`).

**Disposition: CONDITIONAL GO — PyPI/GitHub release complete; only owner
interactive MCP Registry publication remains. No publication, authentication or
credential handling is performed by this workstream.**

## Current verified state

- Published PyPI artifacts from tag `1.1.0`:
  `msmcp-1.1.0-py3-none-any.whl` SHA-256
  `57805fcb5b6e44dacb6916ead5f5a1bd6cb1aa2300b1fc441c820fb7463c6e4d`;
  `msmcp-1.1.0.tar.gz` SHA-256
  `086f46475db53cd058b6ab58d01a8f0ba9e00ec94e116f2a1f89b8b7c98e3d7e`.
- GitHub Release `1.1.0` exists; PyPI trusted-publishing/provenance evidence is
  recorded in `RELEASE_READINESS.md`.
- `server.json` is schema-valid against the local registry schema and official
  `POST https://registry.modelcontextprotocol.io/v0/validate` (HTTP 200,
  `{"valid":true,"issues":[]}` on 2026-12-18).
- Public registry lookup
  `GET https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.janusson%2Fmsmcp`
  returns `count: 0`; no public entry exists yet.
- The PyPI 1.1.0 description contains the ownership token
  `mcp-name: io.github.janusson/msmcp` required for the official registry's
  PyPI namespace proof.

## Shortest reproducible owner-side publication sequence

The complete reviewed procedure is
`docs/registry-publication-1.1.0.md`. In short, on a checkout of tag `1.1.0`
(never an unrelated branch):

```sh
git -C <REPO_ROOT> worktree add --detach /tmp/msmcp-release-1.1.0 1.1.0
cd /tmp/msmcp-release-1.1.0
git rev-parse HEAD   # 4f5a89eb5cbcf9400c8c194c76158c62c77f40fa
mcp-publisher validate server.json
mcp-publisher login github   # interactive device flow; never paste or persist credentials
mcp-publisher publish        # or: mcp-publisher publish server.json
curl -s "https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.janusson%2Fmsmcp"
```

Verify after publish: `metadata.count == 1`, server name
`io.github.janusson/msmcp`, version `1.1.0`, PyPI package `msmcp==1.1.0`, stdio
transport with `runtimeHint: "uvx"`, active/latest metadata, and an HTTP 200
direct lookup. Only then record the registry URL on issue #19 and close it.
Do not re-release 1.1.0, create a new tag, upload new distributions or publish
OCI for this step.

## OCI distribution assessment

OCI image publication is **not justified now**: PyPI wheel/sdist installation
and the locally qualified stdio server meet the offline/onsite deployment
posture, while an image adds registry credentials, base-image CVE/patching,
platform/architecture builds, image-size/dependency qualification and a second
artifact provenance lifecycle. Reassess only if a concrete downstream deployment
requires a prebuilt runtime and accepts that maintenance burden.

## Remaining owner actions

1. Run the interactive registry publication sequence above and verify the live
   entry.
2. Close issue #19 after verification; no agent-side authentication/publication
   is authorized.
