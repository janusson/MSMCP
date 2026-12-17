# Distribution readiness and MCP Registry handoff — issue #19

Assessed on 2026-12-17 from the **released `1.0.4` source tree** (annotated tag
`1.0.4` → commit `106e5ca19fdd5b8113d0cf520ba449e78888e803`). This is a
software/packaging record, not a scientific claim.

## Verified state (2026-12-17)

| Item | Verified reality | Disposition |
|---|---|---|
| GitHub tag/release | Annotated tag `1.0.4` points at commit `106e5ca19fdd5b8113d0cf520ba449e78888e803` (merged PR #137). GitHub Release `MSMCP 1.0.4` published `2026-12-17T19:19:46Z`, not draft/prerelease, no attached assets (PyPI hosts artifacts). | Complete. |
| PyPI publication | `msmcp 1.0.4` published `2026-12-17T19:18:03Z`; `requires-python >=3.13`; workflow run [50133041863](https://github.com/janusson/MSMCP/actions/runs/50133041863) on commit `106e5ca` succeeded for gate/build and PyPI Trusted Publishing upload. | Complete. |
| Artifact integrity | `msmcp-1.0.4-py3-none-any.whl` size 184,593 bytes, SHA-256 `249c1247dd7f2b2cd6bcd614e03eebe5dd3fee2e3a70db10906e6f31f681aef7`; `msmcp-1.0.4.tar.gz` size 835,697 bytes, SHA-256 `11d0cc895450def4501bb678f7fe6c0a5ec2a52a1a01338a8e233973c9743fde`. Downloaded bytes match these digests and GitHub Release body. Wheel RECORD verified (38 entries, no mismatch); metadata has `mcp-name: io.github.janusson/msmcp`; console entry point `msmcp = msmcp.server:main`; sdist contains `server.json` identical to tag `1.0.4` and no traversal. Wheel `msmcp/` source files (34) are byte-identical to published 1.0.3. | Complete. |
| MCP Registry manifest | `server.json` on tag `1.0.4` validates: local JSON Schema check against `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json` (SHA-256 `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`, `$id` verified), official `POST /v0/validate` returned `{"valid": true, "issues": []}`, and `mcp-publisher validate server.json` reported valid. PyPI 1.0.4 README/description contains the boundary-anchored ownership token. | Complete. |
| Public MCP Registry entry | **Absent.** Registry searches at `/v0/servers` and `/v0.1/servers` for `io.github.janusson/msmcp` return `count: 0`; direct server/version lookup returns HTTP 404. | **Remaining owner action** (interactive GitHub device-flow auth + publish). See [`deployment-handoff-issue19.md`](deployment-handoff-issue19.md). |
| Installation commands | Verified from published PyPI `msmcp==1.0.4`: fresh Python 3.13 venv `pip install` + `validation/installed_mcp_qualification.py` passed all checks (version `1.0.4`, 15 tools, ping operational, error recovery, library fallback); `uvx --from msmcp==1.0.4 msmcp`, `uvx --python 3.13 --from msmcp==1.0.4 msmcp`, and isolated `uv tool install --python 3.13 msmcp==1.0.4` all initialized `1.0.4` with 15 tools and operational ping. | Complete. |
| Offline/onsite deployment | Verified from published 1.0.4 wheel: 38-wheel offline wheelhouse (~16 MiB) downloaded on connected host; fresh venv `pip install --no-index --find-links` installed `msmcp==1.0.4`; stdio server initialized `1.0.4` with 15 tools and operational ping. No runtime network access is required for core stdio server use. Optional extras/DreaMS remain separate explicit installs. | Complete. |
| Python/platform compatibility | Metadata `requires-python >=3.13`; wheel is `py3-none-any` (pure Python). Tested on macOS arm64 Python 3.13.18 and 3.14.10: install and stdio initialize/tools-list/ping succeeded on both. Offline dependency wheelhouse is platform/Python-specific (numpy/cryptography etc.), so prepare it on matching target OS/architecture/Python per the documented procedure. Linux/Windows were not independently executed in this check. | Documented; no broader platform claim. |
| Container/OCI | Existing `Dockerfile` remains an optional local packaging starting point only. No image was built/published/registered and `server.json` has no OCI package. | **Approved deferral preserved**; no concrete deployment requirement identified. |

### Release-tree provenance warning

The published `1.0.4` artifacts and `server.json` come from tag `1.0.4` at
commit `106e5ca`. Current `origin/main` (`a56ae15`) is **ahead of the release
tag** with unreleased acquisition-context changes while still declaring version
`1.0.4` in `pyproject.toml`. Do **not** use that unreleased main tree to
validate, rebuild, or re-publish `1.0.4`; use tag `1.0.4` (or the released
sdist/wheel) for release facts. A future release must bump the version before
building artifacts; no new release is created by this handoff.

## Official MCP Registry requirements checked

- Registry requirements:
  <https://github.com/modelcontextprotocol/registry/blob/main/docs/reference/server-json/official-registry-requirements.md>
- Package types/ownership verification:
  <https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/package-types.mdx>
- Quickstart/publication guide:
  <https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/quickstart.mdx>
- Authoritative schema (2025-12-11):
  <https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json>
  (SHA-256 `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`)
- `validation/registry_manifest.py --official-validate` and
  `mcp-publisher validate server.json` both passed on the released tree.
- `server.json` declares `io.github.janusson/msmcp`, version `1.0.4`, PyPI
  package `msmcp==1.0.4` on `https://pypi.org`, `runtimeHint: "uvx"`, stdio
  transport, optional `MSMCP_ALLOWED_ROOT`, website `https://msmcp.dev`, and
  repository ID `1327095941`.

## Installation and offline use

Published install commands (verified above):

```bash
uvx --from msmcp==1.0.4 msmcp
uvx --python 3.13 --from msmcp==1.0.4 msmcp
uv tool install --python 3.13 msmcp==1.0.4
python3.13 -m pip install msmcp==1.0.4
```

Core Python 3.13+ requires only `mcp[cli]`, `pydantic` and `numpy`; no
runtime credentials or hosted service are needed for stdio operation. The
wheel advertises Python `>=3.13`; Python 3.13 and 3.14 passed on macOS arm64.
Metadata has no Python classifiers/licenses fields populated on PyPI
(`License: None`, `classifiers: []`) even though `README.md` declares MIT; that
is a future-release metadata improvement, not a reason to rebuild 1.0.4.

Air-gapped/onsite wheelhouse (verified using published 1.0.4):

```bash
# Connected preparation host: match target Python 3.13+ / OS / architecture.
python3 -m pip download --only-binary=:all: --dest offline-bundle/wheelhouse msmcp==1.0.4

# Transfer offline-bundle/ to the air-gapped host, then:
python3.13 -m venv /opt/msmcp-venv
/opt/msmcp-venv/bin/python -m pip install --no-index \
  --find-links offline-bundle/wheelhouse msmcp==1.0.4
MSMCP_ALLOWED_ROOT=/data /opt/msmcp-venv/bin/msmcp
```

The wheelhouse contains 38 wheels (~16 MiB including dependencies) on the
tested host. Optional extras (`imaging`, `chem`, `numpress`, `ml`) and DreaMS
source/weights are not included and are not required for core offline server
use. The existing `Dockerfile` is not an air-gap install path (it resolves from
an index at build time) and is not published.

## Remaining owner action

The only remaining #19 publication step is the **official MCP Registry
publication**, which requires owner interactive GitHub device-flow
authorization. The exact procedure and post-publish verification commands are
in [`deployment-handoff-issue19.md`](deployment-handoff-issue19.md). No
credentials were requested or persisted, no `gh` OAuth token was used as a
registry token, no new tag/PyPI upload was made, and OCI publication remains
deferred.
