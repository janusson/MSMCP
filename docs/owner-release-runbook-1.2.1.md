# Owner runbook — MSMCP 1.2.1

This runbook covers the locally qualified `1.2.1` corrective release candidate.
Nothing here authorizes a tag, package publication, Registry publication, or
website deployment; each remains an explicit owner decision.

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
publish a `1.2.0` manifest.

## Review and merge the corrective candidate

1. Review the integration PR for `fix/compute-cosine-embedding-roundoff` against
   `main` (`dc91e64`). It contains the embedding cosine endpoint correction,
   regression tests, version `1.2.1` metadata and release documentation.
2. Confirm the signed-embedding endpoint behaviour: embedding scores remain raw
   signed cosines in `[-1, 1]`; only float64 round-off within `1e-12` of `-1`
   or `+1` is snapped to the endpoint; non-finite and genuine out-of-range
   scores still fail closed; classical `[0, 1]` validation is unchanged.
3. Do not include open dependency PR #165 in the release: its `pynumpress
   0.2.0` update conflicts with the qualified `pynumpress==0.1.5` contract.
   Dependency updates and website maintenance are separate.
4. Merge only after hosted `gate` and `container` jobs pass on the exact PR head
   and on the exact resulting `main` commit. If the GitHub Actions billing lock
   recurs, resolve it rather than disabling safeguards.

## Prepare and publish `1.2.1`

Only after separately approving publication and confirming successful hosted
CI on the exact release commit:

1. Verify the approved `main` commit contains `1.2.1` in `pyproject.toml`,
   `uv.lock`, `CITATION.cff` and `server.json`, and confirm the existing
   `1.2.0` tag still points at `dc91e64`.
2. Create a **new** annotated tag `1.2.1` on the exact approved `main` commit;
   never move, delete or reuse `1.2.0`.
3. Push the `1.2.1` tag and use the repository's trusted-publishing workflow.
   Approve the protected `pypi` environment deployment after the workflow wait
   timer when prompted.
4. Verify PyPI serves `msmcp==1.2.1` and GitHub Release `1.2.1` exists with the
   expected metadata and artifact hashes.
5. Install the published `1.2.1` wheel in a clean Python 3.13+ environment and
   run the installed qualification harnesses from a checkout of the exact
   `1.2.1` tag:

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
  `docs/msmcp-site-1.2.1-handoff.md`; deployment remains a separate approval.
  Keep the site's published `1.1.0` claims until the qualified `1.2.1` tag and
  published artifacts are verified.
- Reconcile issues #2 and #103 after publication (their implementation is in
  this candidate but they were not closed by the pre-release work). Keep
  scientific-validation issues #12, #17, #51 and #59 open while independent
  evidence is missing. #7, #9 and #10 remain upstream blockers; #19 remains the
  owner Registry action. Record that `1.2.0` was withheld and superseded by
  `1.2.1`. MSMCP remains maintenance-only after closeout.
