# msmcp-site synchronization handoff — MSMCP 1.1.0

Prepared 2026-12-17 after the controlled MSMCP 1.1.0 publication. This is a
handoff for the `msmcp-site` repository; no site change or deployment is made
by MSMCP release execution.

## Release source of truth

- Published release: `msmcp==1.1.0` on PyPI, GitHub Release/tag `1.1.0` at
  MSMCP `main` commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`.
- Version: `1.1.0`; Python requirement `>=3.13`; 16 advertised tools; MIT.
- Package install command: `uvx --python 3.13 --from msmcp==1.1.0 msmcp`.
- Scientific claims and limitations: `SCIENTIFIC_VALIDATION.md`,
  `RELEASE_READINESS.md`, `VALIDATION_MATCHING_59.md`,
  `VALIDATION_SIGNED_EMBEDDING_103.md`, `VALIDATION_NULL_MODEL_12_51.md`.
- Tool names, schemas and annotations: `src/msmcp/tools/*.py` at tag `1.1.0`.

## Current site state to preserve

- `msmcp-site` `main` at `c61adf1` still contains stale 1.0.2-era claims and
  links (15 tools, old fallback wording, old install pin). Do not treat it as
  an accurate 1.1.0 baseline without review.
- Existing unmerged site branches contain earlier sync work:
  `chore/sync-published-1.0.4` at `f168b9d` and
  `chore/site-1.0.4-readiness` at `057661c`. Preserve that unique work; start
  the 1.1.0 update from the owner-reviewed integration base and rebase/cherry-
  pick only what remains applicable.

## Required 1.1.0 site updates

1. **Central release constants** (`src/data/msmcp.mjs`):
   - set release version to `1.1.0`, tag to `1.1.0`, commit to
     `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`, package pin to
     `msmcp==1.1.0`;
   - advertise **16 tools** and include `assess_acquisition_comparability`;
   - keep classical scoring/eligibility/signed-score policy wording unchanged
     and significance/FDR explicitly not validated/disabled;
   - add optional `MSMCP_JOB_DB` (durable local SQLite jobs; default in-memory;
     single server process per DB path; interrupted jobs report failed, never
     resumed), `MSMCP_MAX_IMZML_PIXELS` (default 262,144), and verify existing
     `MSMCP_DREAMS_CKPT` / optional ML network disclosure wording.
2. **Tools page** (`src/pages/tools.astro`):
   - update count to 16 and add the read-only comparability tool
     `assess_acquisition_comparability`;
   - `openWorldHint` is `true` for `compute_cosine` and `search_library` because
     optional DreaMS/model backends may access the network; do not state all
     tools are `open_world_hint=False`;
   - describe QC/acquisition evidence as bounded descriptive evidence, not a
     numeric noise floor/SNR/isolation purity/confidence;
   - `search_library` refuses unsupported library paths by default; synthetic
     fallback is explicit `MSMCP_LIBRARY_FALLBACK=synthetic` and labelled;
   - structured errors use `isError: true` and `structuredContent.error`;
     unknown arguments are rejected; session survives tool errors;
   - MCP Tasks remain unimplemented/deferred; `check_search_status` /
     `cancel_search` are the job API, with optional SQLite persistence.
3. **Get-started / security / interpretation / workflows pages**:
   - pin all install commands to `msmcp==1.1.0` and Python 3.13+;
   - describe structured errors, path-boundary classification, bounded QC,
     uncalibrated rankings and disabled significance/FDR;
   - preserve offline core/offline wheelhouse instructions; OCI image is still
     not published;
   - avoid claiming real-world accuracy, calibrated confidence, FDR, or numeric
     noise-floor estimation.
4. **Validation and docs links**:
   - point PyPI, GitHub Release, SCIENTIFIC_VALIDATION, ARCHITECTURE,
     CHANGELOG, README and examples links at tag `1.1.0` (not 1.0.2/1.0.4);
   - include the integrated #59, #103 and #12/#51 evidence limitations
     accurately without promoting them to production policy.
5. **Tests and checks**:
   - update `tests/site-contracts.test.mjs` expected version/tag/links/tool
     count and any data assertions;
   - update `scripts/check-upstream.mjs` to verify PyPI version `1.1.0` and
     published release/tag metadata; update `scripts/capture-examples.py`
     expected version only if it pins 1.1.0;
   - run the site gate (`make all` or documented equivalent: build, contract
     tests, link/anchor checks, build verification) and confirm no stale 1.0.2
     or 15-tool claims remain.

## Site owner action

Create a site branch/PR, run the site gates, review generated pages and links,
then merge/deploy through the site's normal workflow. Do not deploy from this
handoff automatically, and do not modify the MSMCP repository from the site
workflow.
