# Owner runbook — MSMCP 1.2.1

This runbook covers the verified `1.2.1` corrective release. The verified
release-code baseline is `main`
`34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce`; a documentation-only reconciliation
commit follows it. Source, artifacts, CI and installed qualification are
complete at that baseline, but the final `origin/main` commit must pass hosted
CI and its sdist must be rebuilt and verified before tagging. Publication, tag
creation, Registry publication and website deployment were not performed and
each remains an explicit owner decision.

## Withheld `1.2.0` tag — preserve, do not publish

As of 2026-12-31, an owner-created, unsigned annotated tag `1.2.0` (tag object
`2d5ffc3609a216f7b590dc23f1221984cf7e5d17`) exists on `origin` at baseline
`dc91e64452e6e1c7bb712e08b9ea25d9592f5326`, which does **not** contain the
endpoint correction. Pushing it triggered Publish run
[`52594704420`](https://github.com/janusson/MSMCP/actions/runs/52594704420):
`gate and build` passed, but the run completed as **cancelled** on 2026-12-30
without uploading to PyPI. No pending deployment remains; PyPI and GitHub
Releases have no `1.2.0` release.

Owner decision: **HOLD `1.2.0` publication; proceed with corrective release
`1.2.1`.** Preserve the `1.2.0` tag exactly where it is. Do not modify, move,
reuse or delete it; do not dispatch or rerun publication for `1.2.0`; do not
publish a `1.2.0` manifest. Verified 2027-01-01: the publish run's upload job
completed cancelled with no upload, the deployment has no pending approval, and
PyPI/GitHub Releases have no `1.2.0` release.

## Verified source and completed pre-publication checks

1. The `1.2.1` source is merged on `main` through verified baseline
   `34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce`: PR #166 endpoint correction
   (`c85962c`), PR #165 qualified `pynumpress==0.1.5` pin (`af0f2b0`) and PR #169
   documentation reconciliation (`34fa38e`). A documentation-only reconciliation
   commit follows that baseline. It contains the embedding cosine endpoint
   correction, regression tests, version `1.2.1` metadata and release
   documentation.
2. Signed-embedding behaviour is unchanged from the accepted contract:
   embedding scores remain raw signed cosines in `[-1, 1]`; only float64
   round-off within `1e-12` of `-1` or `+1` is snapped to the endpoint;
   non-finite and genuine out-of-range scores still fail closed; classical
   `[0, 1]` validation is unchanged.
3. `pynumpress==0.1.5` is retained in `pyproject.toml` and `uv.lock`, the
   `src/msmcp/mzml.py` version guard is intact, and the Dependabot `>0.1.5`
   ignore rule is present. Handle dependency upgrades and website maintenance
   separately.
4. Hosted CI run `53034324785` passed `gate` and `container` on baseline
   `main` `34fa38e` (2026-12-31). Baseline local `make lint`, `make test`,
   `make eval`, deterministic rebuild, fresh sdist install, installed MCP/
   release-client harnesses and Registry manifest validation passed on
   2027-01-01. Before tagging, confirm hosted `gate` and `container` pass on the
   exact final `origin/main` commit (including the docs-only reconciliation),
   rebuild artifacts from that commit, confirm the wheel matches SHA-256
   `9f6b0194b855648760ce89203b4be6c8b330f82a31ccaa1747eb1d317a45ea3b`, and
   record and clean-install the final sdist hash per `RELEASE_READINESS.md`.

## Prepare and publish `1.2.1`

Only after explicitly approving publication from the verified source above:

1. Verify the approved final `origin/main` commit descends from
   `34fa38ec1bf4bcbe4de3e238008eb44ff01a98ce`, includes the docs-only
   reconciliation commit, contains `1.2.1` in `pyproject.toml`, `uv.lock`,
   `CITATION.cff`, `server.json` and `CHANGELOG.md`, has successful hosted
   `gate` and `container` runs, and confirm the existing `1.2.0` tag still
   points at `dc91e64`.
2. Create a **new** annotated tag `1.2.1` on that exact approved final `main`
   commit; never move, delete or reuse `1.2.0`.
3. Push the `1.2.1` tag and use the repository's trusted-publishing workflow.
   Approve the protected `pypi` environment deployment after the workflow wait
   timer when prompted. Do not rerun `52594704420` or publish `1.2.0`.
4. Verify PyPI serves `msmcp==1.2.1` and GitHub Release `1.2.1` exists with the
   expected metadata and artifact hashes: wheel SHA-256
   `9f6b0194b855648760ce89203b4be6c8b330f82a31ccaa1747eb1d317a45ea3b` and the
   sdist hash rebuilt and recorded from the exact tagged final `main` commit
   (baseline `34fa38e` sdist was
   `dd339be5894aac7cb235894f3988d3022c3b3beeeba12f99c233949fe288a26b`; the
   docs-only reconciliation changes the sdist hash).
5. Install the published `1.2.1` wheel from PyPI (not a local file) in a clean
   Python 3.13+ environment and run the installed qualification harnesses from
   an exact detached checkout of tag `1.2.1`:

   ```bash
   python validation/installed_mcp_qualification.py \
     --server-command <FRESH_VENV>/bin/msmcp
   python validation/release_qualification_client.py \
     --server-command <FRESH_VENV>/bin/msmcp
   uv run --no-sync python validation/registry_manifest.py --official-validate
   ```

   On Windows, use the venv's `Scripts/msmcp.exe`. Confirm server version
   `1.2.1`, all 16 tools, schema/error behavior, and stdio workflows.

## MCP Registry (separate owner action)

Only after PyPI contains `msmcp==1.2.1`, use a clean detached checkout of the
approved `1.2.1` tag. Validate `server.json`, then complete the interactive
owner publication steps in `docs/registry-publication-1.2.1.md`:

```bash
mcp-publisher login github
mcp-publisher validate server.json
mcp-publisher publish
```

Verify the public Registry entry names `io.github.janusson/msmcp` version
`1.2.1` and the PyPI package `msmcp==1.2.1`. Do not paste or persist
credentials; do not publish an OCI image.

## Closeout

- Update the site only after `1.2.1` is publicly released, following
  `docs/msmcp-site-1.2.1-handoff.md`; deployment remains a separate approval and
  the site is owned by its separate agent (`msmcp-site` `origin/main`
  `86075d1cfab45c7ec68ee5f34510097ed8883bf6` still pins published `1.1.0`). Keep
  the site's published `1.1.0` claims until the verified `1.2.1` tag and
  published artifacts exist. Do not deploy the stale local
  `release-sync/msmcp-1.2.0-candidate` branch.
- Issue state verified 2027-01-01: #2 and #103 (implemented in `1.2.1`) and
  #12/#59 (research/deferred records) are already closed; #17 and #51 remain
  open research-only, #7, #9 and #10 remain upstream blockers, and #19 remains
  the owner Registry action (the public Registry entry is absent at every
  version, including published `1.1.0`; close #19 only after the `1.2.1` entry
  is independently verified). Record that `1.2.0` was withheld and superseded by
  `1.2.1`. MSMCP remains maintenance-only after closeout.
