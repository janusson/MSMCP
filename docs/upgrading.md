# Upgrading MSMCP

MSMCP targets Python `3.13+` and keeps the core install offline. This page
covers behaviour changes users and MCP hosts need when upgrading.

## 1.1.0 → 1.2.1

`1.2.1` is the corrective release. `1.2.0` was prepared and tagged at `dc91e64`
but its publication was withheld and is superseded by `1.2.1`; no `1.2.0`
release exists on PyPI or GitHub. `1.2.1` includes the `1.2.0` candidate changes
plus the embedding cosine endpoint correction described below.

### Score contract for embedding methods

Classical scoring is unchanged: `msmcp.search.similarity.v1` returns a finite
score in `[0, 1]`, ranks candidates, and is not a probability.

Embedding-scored results (`scoring_method="dreams"` or `"lsm-ms2"`) now report
the raw signed cosine in `[-1, 1]` under
`msmcp.search.similarity.embedding.signed.v1`. Negative scores mean
anti-correlation/divergence, not a mismatch verdict, and are never semantically
clamped or rescaled. Update any client that validates embedding scores as
`[0, 1]` or treats all values as non-negative; clients that only rank by
descending score continue to work. `search_library` provenance names the
applicable contract, and embedding reports state the signed range. A float64
round-off overshoot within `1e-12` of `-1` or `+1` is snapped to that endpoint
rather than rejected; non-finite and genuinely out-of-range scores still fail
closed, and classical `[0, 1]` validation is unchanged. Classical and embedding
scores are never mixed in one ranking.

### Library validation receipts

`search_library` keeps immediate dispatch by default. The new optional
environment variables are:

- `MSMCP_LIBRARY_VALIDATION_MODE=cached` (default): recomputes the file content
  identity and reuses a content/parser-bound validation receipt when one
  matches; on a miss it keeps the bounded first-record probe. A malformed record
  later in the library can still fail the background scan.
- `MSMCP_LIBRARY_VALIDATION_MODE=strict`: parses every record before dispatch;
  any malformed record or unsafe SQLite sidecar fails as a structured tool error
  before a job is created. Cold strict validation costs time proportional to
  library size and runs off the event loop; its report is not cancellable while
  the preflight parse is in progress.
- `MSMCP_LIBRARY_VALIDATION_CACHE`: optional local cache directory for
  content-bound receipts. Cache read/write failures are non-fatal; receipts
  contain no library contents. When a dispatch used a receipt, the scan
  rechecks content identity after scanning and fails the job if the file
  changed. This detects endpoint mutation, not a byte change restored before
  the check (a path-based reader TOCTOU limitation).

Provenance now records `library_validation_mode` and
`library_validation_status` (`cached_receipt`, `full_preflight`,
`first_record_probe` or `synthetic`). Existing tool names, inputs and serialized
response fields are otherwise unchanged; new fields are additive.

### Packaging and distribution

Core dependencies are unchanged (`mcp[cli]>=2.2.0`, `pydantic>=2.12.5`,
`numpy>=1.26.4`). Optional extras remain isolated: `imaging` (imzML),
`numpress`, `chem` (RDKit) and `ml` (Torch; DreaMS weights may download on
first use unless `MSMCP_DREAMS_CKPT` is set). No container is required for
offline use. The latest published release is `msmcp==1.1.0`:

```bash
uvx --python 3.13 --from msmcp==1.1.0 msmcp
```

`1.2.1` is not yet on PyPI while it awaits owner-approved publication
(verified source on `main`; see `RELEASE_READINESS.md`). To try this checkout,
build a wheel and install that artifact (or use the checkout environment
directly):

```bash
uv build --wheel
uvx --python 3.13 --from ./dist/msmcp-1.2.1-py3-none-any.whl msmcp
```

Once `1.2.1` is published, install or pin it with
`uvx --python 3.13 --from msmcp==1.2.1 msmcp`.
