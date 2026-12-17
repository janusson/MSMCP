# Distribution readiness and MCP Registry manifest — issue #19

> **Status update (2026-12-17, 1.1.0 hardening candidate).** `msmcp 1.0.4` is
> the **latest published release** on PyPI from tag `1.0.4` at
> `106e5ca19fdd5b8113d0cf520ba449e78888e803` (publish run
> [50133041863](https://github.com/janusson/MSMCP/actions/runs/50133041863));
> its description contains the `mcp-name: io.github.janusson/msmcp` ownership
> token. No registry entry is published: official MCP Registry publication
> still requires the owner's interactive GitHub device-flow login and has
> **not** been performed. The **unreleased `1.1.0` candidate** (draft PR #143
> plus the stacked protocol/security/distribution hardening pass) advertises
> 16 tools and carries: version `1.1.0` consistently in `pyproject.toml`,
> `uv.lock`, `CITATION.cff` and `server.json`; `license = "MIT"` and
> `license-files = ["LICENSE"]` in package metadata; `additionalProperties:
> false` and structured error contract in tool schemas; hardened non-root
> `Dockerfile` with `validation/container_qualification.py`; and the README
> ownership token preserved in the wheel metadata and sdist `README.md`.
> Registry validation on the candidate `server.json`: schema URL
> `2025-12-11`, schema SHA-256
> `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`,
> `schema_valid: true`, official `POST /v0/validate` returned `{"valid": true,
> "issues": []}`. Exact candidate SHA, artifact digests, CI results and owner
> actions are in [`../RELEASE_READINESS.md`](../RELEASE_READINESS.md). The body
> below preserves the 1.0.3/1.0.4 distribution work record.

Assessed on 2026-12-17. This document reconciles issue #19 with the currently
published package, the merged v1.0.3 maintenance baseline and the existing
release infrastructure. It is a software/packaging record, not a scientific
claim.

## Current state and issue #19 reconciliation

| Issue #19 item | Current reality (2026-12-17) | Disposition |
|---|---|---|
| PyPI/package publication | `msmcp 1.0.3` is published on PyPI (wheel and sdist uploaded 2026-12-17T01:27Z) from annotated tag `1.0.3` at `98b79b2cb5ec74da9596e77c6c8b3745a2642f0c`, which is `origin/main`. The publish workflow run [49948230171](https://github.com/janusson/MSMCP/actions/runs/49948230171) succeeded for both `gate and build` and `upload to PyPI`. | Done for 1.0.3. The original "no published package" text in issue #19 is obsolete. |
| `server.json` MCP Registry manifest | No manifest existed before this change. Added at the repository root, targeting the next registry-ready candidate `1.0.4`. | Prepared and schema-validated; registry publication is not authorized/performed. |
| Package ownership token for registry | PyPI description for the already-published `1.0.3` does **not** contain `mcp-name: io.github.janusson/msmcp` (it was not present when 1.0.3 uploaded; PyPI cannot overwrite a version). The candidate README now carries the token, and the built 1.0.4 wheel metadata contains it. | Requires a new package release (candidate `1.0.4`) before the official registry will accept a PyPI publish. |
| Tagged release publishes installable artefacts | `1.0.3` tag + successful `publish.yml` gate/build/PyPI upload; PyPI has `msmcp-1.0.3-py3-none-any.whl` and `msmcp-1.0.3.tar.gz`. | Satisfied for 1.0.3. |
| Container image | The `Dockerfile` is hardened for least-privilege local packaging: locked `uv sync --frozen --no-dev`, non-root UID/GID `10001:10001`, non-writable `/app`, direct `/app/.venv/bin/msmcp` entrypoint with `UV_NO_SYNC=1`/`UV_NO_CACHE=1`, default `MSMCP_ALLOWED_ROOT=/data`, stdio only. `validation/container_qualification.py` and the CI `container` job execute it under read-only root, `--network none`, `--cap-drop ALL` and `no-new-privileges` (see `RELEASE_READINESS.md` for the exact hosted result). | **Not publishing or registering an OCI image.** Not added to `server.json`. Retain `Dockerfile` only as optional local packaging; do not create a container merely to tick the historical checklist. |
| Air-gapped/onsite install documentation | Previously only source checkout install was documented. Added tested wheelhouse procedure below and linked from README. | Documented and tested on a fresh offline install. |
| No runtime network dependency | Core installation (no optional extras) verified over stdio from an offline wheelhouse; no network accessed during server startup/initialize/tools/list/ping or the installed qualification workflow. Optional ML backends are explicitly disclosed: `compute_cosine`/`search_library` set `openWorldHint: true`; DreaMS weights download only when that backend is selected without `MSMCP_DREAMS_CKPT`; `MSMCP_LSM_MS2_CKPT` is always local; missing checkpoints fail with actionable structured errors. Imaging/ML extras remain separate. | Preserved and disclosed. |

Issue #19's body and GitHub metadata were not edited (no external issue/PR
changes). `RELEASE_READINESS.md` remains the historical 1.0.2 qualification
record; maintained README/ARCHITECTURE/roadmap statements were reconciled to
the published 1.0.3 state and this 1.0.4 candidate.

## Official MCP Registry requirements verified

Sources checked on 2026-12-17:

- Official registry requirements:
  <https://github.com/modelcontextprotocol/registry/blob/main/docs/reference/server-json/official-registry-requirements.md>
- `server.json` format examples:
  <https://github.com/modelcontextprotocol/registry/blob/main/docs/reference/server-json/generic-server-json.md>
- Package types and ownership verification:
  <https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/package-types.mdx>
- Current authoritative JSON Schema (2025-12-11):
  <https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json>
  (SHA-256 `3fba09590c99f61735d234822279f4223fab9e300c0a81e81c91ab62a4114de0`;
  `$id` matches the URL; registry repo embeds the same schema at
  `internal/validators/schemas/2025-12-11.json`).

Applied rules:

- `name` is reverse-DNS `io.github.janusson/msmcp`; GitHub namespace ownership is
  verified by registry authentication (owner GitHub account `janusson`).
- `description` is 1–100 characters; `version` is a specific version (not a
  range or `latest`), matching the package version; `packages` uses
  `registryType: "pypi"`, restricted `registryBaseUrl: "https://pypi.org"`,
  `identifier: "msmcp"`, exact package version, and `transport.type: "stdio"`.
- PyPI packages use `runtimeHint: "uvx"` (official Python package example) and
  the `msmcp` console script (`msmcp = "msmcp.server:main"`).
- Package ownership verification for PyPI reads the package README/description
  from the PyPI JSON API and requires the boundary-anchored token
  `mcp-name: io.github.janusson/msmcp` (an HTML comment is accepted).
- The official `/v0/validate` endpoint checks schema, semantics and submission
  limits. It does **not** check PyPI existence or package ownership; publish
  performs the ownership/package checks. Passing `/v0/validate` therefore does
  not allow publishing an unowned or missing package.
- Official publish limits: compact submitted JSON ≤ 128 KiB; each package/remote
  string ≤ 4,096 UTF-8 bytes; `_meta` is unnecessary here.

`validation/registry_manifest.py` validates `server.json` against the
authoritative schema (fetched from `$schema`, or supplied with `--schema-file`),
checks the local README ownership token, and can optionally call the public
`/v0/validate` endpoint. It runs only as an explicit release check; the server
and normal test suite make no network calls.

Observed validation for this candidate `server.json`:

- Local JSON Schema validation (`jsonschema` Draft 7 against the fetched
  2025-12-11 schema): **valid, no errors**.
- Official `POST https://registry.modelcontextprotocol.io/v0/validate`: **HTTP
  200, `{"valid": true, "issues": []}`**.
- Local README ownership token check: **present**.
- Built candidate wheel metadata contains `mcp-name: io.github.janusson/msmcp`:
  **verified**.

The publish-time ownership gap for 1.0.3 was verified independently: the PyPI
JSON description for `msmcp 1.0.3` has no `mcp-name` occurrence, while the
candidate 1.0.4 wheel description does.

## Package identity, entry point and installation verification

- **Distribution:** `msmcp` (PyPI), also import package `msmcp`.
- **Console entry point:** `msmcp = msmcp.server:main`; `python -m msmcp.server`
  is the same server entry.
- **Server transport:** stdio only; diagnostics go to stderr; no credentials,
  hosted service or runtime network call.
- **Published 1.0.3 check:** `uv tool run --from msmcp==1.0.3 msmcp` in a fresh
  temp cache completed the MCP `initialize` handshake with
  `serverInfo.version == "1.0.3"`, advertised all 15 tools, and returned an
  operational `ping` response.
- **Candidate 1.0.4 check:** built `msmcp-1.0.4-py3-none-any.whl` and ran
  `uv tool run --from <candidate-wheel> msmcp`; the process completed the
  `initialize` handshake with `serverInfo.version == "1.0.4"`, advertised all 15
  tools, and returned an operational `ping` response. The same candidate built
  via `uv build` contains `entry_points.txt` with
  `msmcp = msmcp.server:main` and includes `server.json` in the sdist.
  Once the owner publishes `msmcp==1.0.4`, the registry's uvx command is the
  same form: `uvx --from msmcp==1.0.4 msmcp` (or `uv tool install msmcp==1.0.4`).

## Offline / air-gapped installation

The core server requires Python 3.13 and three declared runtime dependencies
(`mcp[cli]`, `pydantic`, `numpy`); the wheel and its dependency wheels can be
carried as a wheelhouse. No runtime network access is needed. Build the
wheelhouse on a connected machine matching the target's Python 3.13 version,
OS and architecture (dependency wheels include platform-specific binaries such
as `numpy` and `cryptography`).

Tested procedure:

```bash
# Connected preparation machine (same Python 3.13 OS/architecture as target)
uv build --out-dir offline-bundle/dist
uv export --locked --no-dev --no-emit-project --format requirements-txt \
  -o offline-bundle/requirements.txt
python3.13 -m pip download --only-binary=:all: \
  -r offline-bundle/requirements.txt -d offline-bundle/wheelhouse
cp offline-bundle/dist/msmcp-*.whl offline-bundle/wheelhouse/

# Transfer offline-bundle/ to the air-gapped machine, then:
python3.13 -m venv /opt/msmcp-venv
/opt/msmcp-venv/bin/python -m pip install --no-index \
  --find-links offline-bundle/wheelhouse msmcp==1.0.4
MSMCP_ALLOWED_ROOT=/data /opt/msmcp-venv/bin/msmcp
```

Tested result on 2026-12-17 with the candidate tree: the wheelhouse contained
38 wheels (about 16 MiB including dependencies); `pip install --no-index
--find-links` installed `msmcp==1.0.4` into a fresh Python 3.13.12 venv with no
index access; the installed `bin/msmcp` started the real stdio server and the
existing `validation/installed_mcp_qualification.py` workflow passed all 15
tools with server metadata version `1.0.4` and clean tool error recovery. The
optional extras (`imaging`, `chem`, `numpress`, `ml`) and DreaMS source install
are **not** in the core wheelhouse and are not required for the offline server;
add their wheels separately only if needed. If the target uses `uv` instead of
`pip`, `uv pip install --offline --no-index --find-links ...` is the equivalent
once `uv` is available; standard `venv` + `pip` is shown because it needs no
extra package runner.

## Container decision

The hardened `Dockerfile` is small, pinned to a base image digest with
`uv sync --frozen --no-dev`, runs non-root with non-writable application code,
and is qualified under read-only/network-disabled/dropped-capability settings in
CI, but it is not part of the registry manifest and is not published. OCI
distribution here would add:

- separate image build/publish, base-image and lockfile maintenance, and an
  `io.modelcontextprotocol.server.name` annotation/OCI ownership workflow;
- host file access friction (bind mounts, UID/root permissions, allowed-root
  configuration) for a local stdio server whose purpose is reading user
  acquisitions from disk;
- image size for optional extras (`imaging` pulls the imaging stack; `ml` pulls
  Torch), while the core PyPI wheel is ~184 KiB and works offline from a
  16 MiB wheelhouse.

There is no demonstrated deployment requirement that the PyPI wheel + offline
wheelhouse does not already satisfy. Decision: **do not publish or register an
OCI image, and do not add an `oci` package entry to `server.json`.** Keep the
existing Dockerfile as an optional local packaging starting point, documented
as not a release/registry/air-gap path. Revisit only with a concrete managed
container-runtime requirement, and then add CI build, scan and signing before
advertising it.

## Existing publication infrastructure verification

Inspected without reading or exposing credential values:

- `.github/workflows/publish.yml` triggers on version tags `[0-9]*` or explicit
  `workflow_dispatch` with an existing tag; runs `uv sync --extra dev --locked`,
  `ruff format --check`, `ruff check`, `mypy`, `basedpyright`, `pytest`, the
  eval notebook, a tag-must-equal-packaged-version check, `uv build`, artifact
  upload, and a separate `pypi` environment publish job using PyPI Trusted
  Publishing (`id-token: write`, `pypa/gh-action-pypi-publish@release/v1`). No
  repository secret or token is used or required in the workflow.
- GitHub repository secret names query returned no configured secrets; only
  metadata was queried, never values. The `pypi` GitHub environment exists;
  its observed protection rules include required-reviewers/wait-timer/branch
  policy entries with zero required reviewers at inspection time (an owner may
  choose to add reviewer protection before future tags).
- Run [49948230171](https://github.com/janusson/MSMCP/actions/runs/49948230171)
  for tag `1.0.3` / commit `98b79b2` completed successfully for both gate/build
  and PyPI upload. PyPI metadata matches the tag's declared version and entry
  point; artifact digests recorded by PyPI on 2026-12-17:

| Artifact | SHA-256 | Uploaded (UTC) |
|---|---|---|
| `msmcp-1.0.3-py3-none-any.whl` | `2116d515e709e227239163553b0c889640f98952461475950c27f3e491124ab7` | 2026-12-17T01:27:22Z |
| `msmcp-1.0.3.tar.gz` | `bfdd6129d00d886ee917b6f3cc680199e2405f8dbfdb6fc77c5f465a1332762b` | 2026-12-17T01:27:24Z |

GitHub Release objects exist only for `1.0.0`; annotated tags `1.0.2` and
`1.0.3` exist and PyPI publication succeeded without a GitHub Release object.
No tag, release, upload, registry registration or deployment was performed by
this task.

## Candidate contents and owner actions

Branch `feat/issue19-registry-distribution` prepares the minimal next package
candidate (`1.0.4`):

- `server.json` at repository root (schema `2025-12-11`, name
  `io.github.janusson/msmcp`, repository ID `1327095941`, PyPI package `msmcp`
  version `1.0.4`, `runtimeHint: "uvx"`, stdio, optional
  `MSMCP_ALLOWED_ROOT`).
- README ownership token `<!-- mcp-name: io.github.janusson/msmcp -->`; README
  install/status/container sections reconciled with 1.0.3 publication and
  offline install.
- Hermetic tests `tests/test_distribution.py` plus opt-in validator
  `validation/registry_manifest.py`.
- Candidate version `1.0.4` in `pyproject.toml`, `uv.lock`, `CITATION.cff` and
  `CHANGELOG.md` `[Unreleased]`.

Required owner sequence (not performed here): review/merge this candidate;
authorize and create tag `1.0.4` and run the existing PyPI publish workflow;
verify the published PyPI 1.0.4 description contains the `mcp-name` token;
re-run `validation/registry_manifest.py --official-validate`; then, only with
explicit authorization, authenticate with `mcp-publisher login github` and
publish `server.json` to the official registry. If the owner instead wants a
GitHub Release object or a container image later, that is a separate explicit
decision; no credentials or release policy were changed.
