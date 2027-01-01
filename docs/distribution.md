# Distribution readiness and MCP Registry handoff — issue #19

First assessed on 2026-12-17 from the released `1.0.4` source tree, then
updated after the `1.1.0` release from tag `1.1.0` → commit
`4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`. This is a software/packaging
record, not a scientific claim.

> **Status update (2026-12-17, MSMCP 1.1.0 published).** `msmcp 1.1.0` is now
> the latest published release on PyPI and GitHub Release (tag `1.1.0`,
> workflow run `50185263222`), with 16 tools, version `1.1.0` consistently in
> `pyproject.toml`, `uv.lock`, `CITATION.cff` and `server.json`, MIT licence
> metadata, structured error contract/`additionalProperties: false`,
> hardened non-root `Dockerfile` qualified in hosted CI, and the README
> ownership token preserved in wheel metadata/sdist `README.md`. Registry
> validation on the released `server.json` passed; **no public MCP Registry
> entry is published yet**. The approved OCI publication deferral remains.
> Final artifact hashes, CI results, evidence and limitations are in
> `RELEASE_READINESS.md`; interactive owner registry publication steps are in
> `docs/registry-publication-1.1.0.md`.
>
> **Release-source update (reconciled 2027-01-01).** `1.2.1` corrective release
> source is verified at baseline `main`
> `34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce` (PR #166 endpoint fix `c85962c`,
> PR #165 qualified `pynumpress==0.1.5` pin `af0f2b0`, PR #169 docs `34fa38e`),
> with package, `uv.lock`, `CITATION.cff` and `server.json` metadata at `1.2.1`
> and owner registry steps in `docs/registry-publication-1.2.1.md`. Hosted CI
> run `53034324785` passed `gate` and `container` on baseline `34fa38e`; a
> docs-only reconciliation commit follows and must pass hosted CI on the final
> `main` commit before tagging. `1.2.1` is not yet tagged or published; `1.2.0`
> was not published (Publish run `52594704420` on tag
> `1.2.0` at `dc91e64` was cancelled before upload, with no pending deployment;
> the existing `1.2.0` tag is preserved unchanged and must not be modified or
> published). Verified live 2027-01-01: `1.1.0` is latest on PyPI and GitHub
> Releases (no `1.2.0`/`1.2.1`), and the public MCP Registry lookup returns
> `count: 0` (no entry at any version, including `1.1.0`).

## Verified published state (1.0.4, released tree)

| Item | Verified reality | Disposition |
|---|---|---|
| GitHub tag/release | Annotated tag `1.0.4` points at commit `106e5ca19fdd5b8113d0cf520ba449e78888e803` (merged PR #137). GitHub Release `MSMCP 1.0.4` published `2026-12-17T19:19:46Z`, not draft/prerelease, no attached assets (PyPI hosts artifacts). | Complete. |
| PyPI publication | `msmcp 1.0.4` published `2026-12-17T19:18:03Z`; `requires-python >=3.13`; workflow run [50133041863](https://github.com/janusson/MSMCP/actions/runs/50133041863) on commit `106e5ca` succeeded for gate/build and PyPI Trusted Publishing upload. | Complete. |
| Artifact integrity | `msmcp-1.0.4-py3-none-any.whl` size 184,593 bytes, SHA-256 `249c1247dd7f2b2cd6bcd614e03eebe5dd3fee2e3a70db10906e6f31f681aef7`; `msmcp-1.0.4.tar.gz` size 835,697 bytes, SHA-256 `11d0cc895450def4501bb678f7fe6c0a5ec2a52a1a01338a8e233973c9743fde`. Downloaded bytes match these digests and GitHub Release body. Wheel RECORD verified (38 entries, no mismatch); metadata has `mcp-name: io.github.janusson/msmcp`; console entry point `msmcp = msmcp.server:main`; sdist contains `server.json` identical to tag `1.0.4` and no traversal. Wheel `msmcp/` source files (34) are byte-identical to published 1.0.3. | Complete. |
| MCP Registry manifest | `server.json` on tag `1.0.4` validates: local JSON Schema check against `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json` (SHA-256 `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`, `$id` verified), official `POST /v0/validate` returned `{"valid": true, "issues": []}`, and `mcp-publisher validate server.json` reported valid. PyPI 1.0.4 README/description contains the boundary-anchored ownership token. | Complete. |
| Public MCP Registry entry | **Absent.** Registry searches at `/v0/servers` and `/v0.1/servers` for `io.github.janusson/msmcp` return `count: 0`; direct server/version lookup returns HTTP 404. | **Remaining owner action** (interactive GitHub device-flow auth + publish). See [`deployment-handoff-issue19.md`](deployment-handoff-issue19.md). |
| Installation commands | Verified from published PyPI `msmcp==1.0.4`: fresh Python 3.13 venv `pip install` + `validation/installed_mcp_qualification.py` passed all checks (version `1.0.4`, 15 tools, ping operational, error recovery, library fallback); `uvx --from msmcp==1.0.4 msmcp`, `uvx --python 3.13 --from msmcp==1.0.4 msmcp`, and isolated `uv tool install --python 3.13 msmcp==1.0.4` all initialized `1.0.4` with 15 tools and operational ping. | Complete. |
| Offline/onsite deployment | Verified from published 1.0.4 wheel: 38-wheel offline wheelhouse (~16 MiB) downloaded on connected host; fresh venv `pip install --no-index --find-links` installed `msmcp==1.0.4`; stdio server initialized `1.0.4` with 15 tools and operational ping. No runtime network access is required for core stdio server use. Optional extras/DreaMS remain separate explicit installs; optional ML network access is disclosed. | Complete. |
| Python/platform compatibility | Metadata `requires-python >=3.13`; wheel is `py3-none-any` (pure Python). Tested on macOS arm64 Python 3.13.18 and 3.14.10: install and stdio initialize/tools-list/ping succeeded on both. Offline dependency wheelhouse is platform/Python-specific (numpy/cryptography etc.), so prepare it on matching target OS/architecture/Python per the documented procedure. Linux/Windows were not independently executed in this check. | Documented; no broader platform claim. |
| Container/OCI | The `Dockerfile` is hardened for least-privilege local packaging: locked `uv sync --frozen --no-dev`, non-root UID/GID `10001:10001`, non-writable `/app`, direct `/app/.venv/bin/msmcp` entrypoint with `UV_NO_SYNC=1`/`UV_NO_CACHE=1`, default `MSMCP_ALLOWED_ROOT=/data`, stdio only. `validation/container_qualification.py` and the CI `container` job execute it under read-only root, `--network none`, `--cap-drop ALL` and `no-new-privileges`. No OCI image is published/registered and `server.json` has no OCI package. | **Approved deferral preserved**; optional local packaging only; no concrete deployment requirement identified. |

### Release-tree provenance warning

The published `1.1.0` artifacts and `server.json` come from tag `1.1.0` at
commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`; published `1.0.4` artifacts
come from tag `1.0.4` at commit `106e5ca`. Validate or rebuild released
artifacts from the matching tag (or downloaded sdist/wheel), not from an
unrelated branch. Any future release must use a bumped version; no new release
is created by this handoff.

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
  `mcp-publisher validate server.json` both passed on the released tag `1.0.4` and tag `1.1.0` manifests.
- `server.json` declares `io.github.janusson/msmcp`, PyPI package `msmcp` on
  `https://pypi.org`, `runtimeHint: "uvx"`, stdio transport, optional
  `MSMCP_ALLOWED_ROOT`, website `https://msmcp.dev`, repository ID `1327095941`,
  and version `1.0.4` on tag `1.0.4` (`1.1.0` on tag `1.1.0`).

## Installation and offline use

Published 1.0.4 install commands (verified):

```bash
uvx --from msmcp==1.0.4 msmcp
uvx --python 3.13 --from msmcp==1.0.4 msmcp
uv tool install --python 3.13 msmcp==1.0.4
python3.13 -m pip install msmcp==1.0.4
```

Core Python 3.13+ requires only `mcp[cli]`, `pydantic` and `numpy`; no
runtime credentials or hosted service are needed for stdio operation. Optional
ML extras are separate: `dreams` downloads weights from upstream on first use
unless `MSMCP_DREAMS_CKPT` names a pre-provisioned local checkpoint, and
`lsm-ms2` requires a local checkpoint via `MSMCP_LSM_MS2_CKPT`. Those optional
network-accessing calls are marked `openWorldHint: true`; the core server makes
no runtime network calls.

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
use. The `Dockerfile` is not an air-gap install path (it resolves from an index
at build time) and is not published.

## Container decision (preserved)

The hardened `Dockerfile` is a qualified optional local packaging starting
point, not a published release/registry/air-gap path. OCI publication would add
separate image build/publish, base-image and lockfile maintenance, an OCI
ownership annotation workflow, bind-mount/UID friction for a local stdio server,
and image-size obligations for optional extras. The core PyPI wheel is ~184 KiB
and installs offline from a ~16 MiB wheelhouse; no concrete deployment
requirement justifies an image now. Decision: **do not publish or register an
OCI image, and do not add an `oci` package entry to `server.json`.** Revisit
only with a concrete managed container-runtime requirement, and then add CI
build, scan and signing before advertising it.

## Remaining owner action

The only remaining #19 publication step is the **official MCP Registry
publication**, which requires owner interactive GitHub device-flow
Authorization. The published `1.1.0` procedure and post-publish verification
commands are in [`deployment-handoff-issue19.md`](deployment-handoff-issue19.md)
and the verified-but-unpublished `1.2.1` owner procedure is in
[`registry-publication-1.2.1.md`](registry-publication-1.2.1.md). No
credentials were requested or persisted, no `gh` OAuth token was used as a
registry token, no new tag/PyPI upload was made, and OCI publication remains
deferred. The `1.2.1` manifest must not be published until `msmcp==1.2.1` exists on PyPI from an approved, tagged release.
Do not publish a manifest whose package version is absent from PyPI.
