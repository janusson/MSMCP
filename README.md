# MSMCP

<!-- mcp-name: io.github.janusson/msmcp -->

**MSMCP connects mass spectrometry data to AI tools.** It is a local, offline
Model Context Protocol (MCP) server that lets an LLM host read mzML/MGF
acquisitions and spectral libraries, compute deterministic mass-spectrometry
results, and keep large spectra on the server instead of in the conversation.

[![Website: msmcp.dev](https://img.shields.io/badge/website-msmcp.dev-9B5DE5)](https://msmcp.dev)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Status.** `1.1.0` is the latest published release on PyPI and GitHub Release.
This tree prepares the unreleased `1.2.0` release candidate (see
[`CHANGELOG.md`](CHANGELOG.md) and [`docs/release-1.2.0-candidate.md`](docs/release-1.2.0-candidate.md));
publication requires explicit owner approval. MSMCP is in maintenance-only mode:
accepted work is limited to confirmed defects, security, dependency/MCP
compatibility, material usability problems and justified analytical
corrections — not recurring research or feature development. See
[`docs/roadmap.md`](docs/roadmap.md) for the maintained policy and deferred
items.

## What it does

MSMCP exposes 16 tools to any MCP host over stdio:

- **Ingest and inspect** acquisitions: mzML (plain, gzip, optional MS-Numpress),
  MGF, and optional imzML imaging.
- **Search local spectral libraries** (MSP/NIST text, MGF, documented SQLite
  peak stores) with classical cosine scoring or optional foundation-model
  embeddings, dispatched as asynchronous jobs.
- **Compute** exact-mass adduct shifts, isotope envelopes, precursor ppm
  validation, spectra similarity and descriptive QC/chromatogram metrics.
- **Assess comparability** from explicit mass/retention-time anchors and
  acquisition profiles without silently recalibrating data.
- **Trace every result** with immutable provenance: operation, parameters,
  source path, reader backend, content digest and software/model versions.

The core server is self-contained and makes no network calls during normal
operation. Optional embedding backends (`dreams`, `lsm-ms2`) are separate
installs and may download model weights on first use unless a local checkpoint
is configured. Results are deterministic calculations and rankings, not
compound identifications or calibrated probabilities.

## Install and connect

Requires Python `3.13+`. Run the published package with `uv` without cloning:

```bash
uvx --python 3.13 --from msmcp==1.1.0 msmcp
# or install it as a tool:
uv tool install --python 3.13 msmcp==1.1.0
msmcp
```

(For this unreleased `1.2.0` candidate, install from the checkout or a built
wheel; see [`docs/upgrading.md`](docs/upgrading.md).)

Example host configuration for **Zed** (`.zed/settings.json` in this repository):

```json
{
  "context_servers": {
    "msmcp": {
      "command": "uv",
      "args": ["run", "msmcp"],
      "env": {}
    }
  }
}
```

Standard MCP stdio servers can likewise launch `msmcp` directly (or
`uv run msmcp` from a source checkout). Offline installations, optional extras,
the hardened local `Dockerfile` (optional, not published) and the MCP Registry
handoff are in [`docs/distribution.md`](docs/distribution.md) and
[`docs/registry-publication-1.2.0.md`](docs/registry-publication-1.2.0.md).

## Try the worked example

`examples/caffeine_spectrum.mgf` and `examples/caffeine_library.msp` are
**synthetic demonstration fixtures**, not measured data. From the repository
root, ask the agent to:

> Load `examples/caffeine_spectrum.mgf` and search it against
> `examples/caffeine_library.msp` with `instrument_class="orbitrap"`.

Or run the tools directly:

```text
load_spectrum(file_path="examples/caffeine_spectrum.mgf", spectrum_index=0)
  -> {"reference": "ptr:spectrum:…", "format": "MGF", "ms_level": 2,
      "precursor_mz": 195.0877, "n_peaks": 4, "provenance": {...}}

search_library(spectrum_reference="ptr:spectrum:…",
               database_file="examples/caffeine_library.msp",
               instrument_class="orbitrap")
  -> job ID; poll with check_search_status(job_id=...)
```

The report carries a `REAL LIBRARY — READ FROM DISK` banner and ranks the
synthetic caffeine record first (`Score 1.0000`) for the MS2 query. The example
demonstrates search mechanics only; it does not identify a compound. The
executable offline workflows are in [`examples/README.md`](examples/README.md).

## Tool reference

| Tool | Module | Purpose |
|---|---|---|
| `ping` | `tools/system.py` | Diagnostic health check |
| `load_mzml_summary` | `tools/io.py` | First-N-spectra text summary of a local mzML file |
| `list_spectra` | `tools/io.py` | Index spectra (index, MS level, RT, precursor m/z, peak count), with MS-level/min-peak filters |
| `load_spectrum` | `tools/io.py` | Parse one spectrum and register it server-side as a `DataReference` |
| `describe_spectra` | `tools/io.py` | Identity, peak count and TIC of many spectra from one read and one digest of the file; complete or refused |
| `extract_chromatograms` | `tools/chromatograms.py` | Bounded structured TIC, BPC and XIC traces from one complete mzML read |
| `summarise_reference` | `tools/io.py` | Summarise a stored spectrum without re-reading the file |
| `release_reference` | `tools/io.py` | Release a stored reference immediately |
| `predict_adduct_offset` | `tools/chem.py` | Exact mass shift for 14 canonical adducts |
| `annotate_isotopes` | `tools/chem.py` | Exact M…M+n isotope envelope from a formula or (optional RDKit) SMILES |
| `validate_precursor` | `tools/similarity.py` | Precursor mass-error gate at the instrument-class tolerance |
| `compute_cosine` | `tools/similarity.py` | Classical or embedding similarity for inline or referenced peak lists |
| `generate_qc_summary` | `tools/qc.py` | Descriptive QC metrics and bounded acquisition-aware evidence |
| `assess_acquisition_comparability` | `tools/comparability.py` | Calibration/alignment fits and separate mass/RT/context comparability evidence |
| `search_library` | `tools/search.py` | Asynchronous similarity-ranked library search over MSP/MGF/SQLite |
| `check_search_status` | `tools/search.py` | Poll a job; report delivered once, later polls return a digest (`full_report=True` re-requests) |
| `cancel_search` | `tools/search.py` | Cancel a pending/running job; partial output is discarded |

### Score contract and interpretation

- **Classical similarity** uses `msmcp.search.similarity.v1`: finite scores in
  `[0, 1]`, ranking candidates only. It is not a probability or calibrated FDR.
- **Embedding similarity** (`scoring_method="dreams"` or `"lsm-ms2"`) uses
  `msmcp.search.similarity.embedding.signed.v1`: the raw signed cosine in
  `[-1, 1]`. Negative values mean anti-correlation/divergence, not a mismatch
  verdict, and are never clamped or rescaled. Embedding methods require the
  optional backend/checkpoint; otherwise they fail closed with a structured
  error. In embeddings the comparison is whole-spectrum, so peak-match counts
  are not reported.
- **Search significance is uncalibrated.** Production search does not report or
  filter on p-values, q-values or FDR. See
  [`docs/evidence-and-interpretation.md`](docs/evidence-and-interpretation.md)
  and [`VALIDATION_SIGNIFICANCE.md`](VALIDATION_SIGNIFICANCE.md).

### Library validation modes

`search_library` parses libraries through the same `SecurityPolicy` as
acquisitions. Library formats are `.msp`/`.msp.gz`, `.mgf`/`.mgf.gz`, and
documented read-only sidecar-free `.sqlite`/`.db` stores
([`docs/sqlite_schema.md`](docs/sqlite_schema.md)); unsupported formats are
refused unless the exact `MSMCP_LIBRARY_FALLBACK=synthetic` opt-in is set.

- `MSMCP_LIBRARY_VALIDATION_MODE=cached` (default): hashes the file content and
  reuses a content/parser-bound receipt when valid; on a miss it runs the
  bounded first-record probe and reports validation status honestly.
- `MSMCP_LIBRARY_VALIDATION_MODE=strict`: fully parses every record before
  dispatch and fails with a structured tool error on malformed data or SQLite
  sidecars; the preflight runs off the event loop and is not cancellable while
  parsing. Successful validation stores a receipt when the cache is writable.
- `MSMCP_LIBRARY_VALIDATION_CACHE` sets the local receipt cache directory;
  cache failures are non-fatal and receipts contain no library contents. After
  a scan that used a receipt, content identity is rechecked so changed bytes
  fail the job (this catches endpoint changes, not a temporary change restored
  before the check).

## Supported input formats

| Format | Reader | Notes |
|---|---|---|
| `.mzML`, `.mzML.gz` | `msmcp.mzml` | Core, dependency-free; MS-Numpress arrays need `numpress` extra |
| `.mgf`, `.mgf.gz` | `msmcp.mgf` | Core; malformed peak lines raise typed errors |
| `.msp`, `.msp.gz` | `msmcp.library` | Local library search; metadata-only records are skipped and counted |
| `.sqlite`, `.db` | `msmcp.library` | Read-only sidecar-free peak stores |
| `.imzML` (+ `.ibd`) | optional `imaging` extra | Requires the lowercase imaging `massflow` distribution; separate from analytical MassFlow |
| `.raw`, `.d`, `.wiff`, `.mzXML` | — | Refused with vendor conversion guidance |

Optional extras are isolated: `imaging` (imzML), `numpress` (MS-Numpress),
`chem` (RDKit SMILES conversion) and `ml` (Torch for optional embedding
backends; DreaMS weights download on first use unless `MSMCP_DREAMS_CKPT` is
set). The core install and stdio server need none of them.

## Server-side data references

`load_spectrum` stores parsed peaks in a bounded, TTL-limited server-side store
and returns an opaque `ptr:spectrum:…` reference plus metadata and provenance.
The payload is never serialised through MCP/JSON; references are immutable,
namespaced, bounded (`MSMCP_MAX_REFERENCES`, `MSMCP_MAX_TOTAL_BYTES`), and can
be released immediately. They are distinct from search job IDs, which track
work in flight.

## Provenance

Every derived result carries immutable provenance — operation, parameters,
source path/format/reader backend/content digest, parent references and software
versions. Digests cover complete sources up to the configured provenance digest
budget (500 MiB for `load_spectrum`/`describe_spectra`/`extract_chromatograms`, 64 MiB otherwise;
larger files report `digest: null`). Provenance records how a result was
produced; it is not a safety certification of the input.

## Instrument classes

Several tools apply an experimental threshold: the `validate_precursor` gate,
the `compute_cosine`/`search_library` MS2 matching window and the
`generate_qc_summary` diagnostic-ion window. Each comes from the per-call
`instrument_class` argument (default `generic`); the response states the values
applied and their source. Search applies the precursor gate only when the query
is MS2 and states a precursor; historical profile FDR values are not applied.

| Class | Precursor gate | MS2 / diagnostic-ion window |
|---|---|---|
| `generic` (default) | 5.0 ppm | 0.02 Da |
| `orbitrap` | 5.0 ppm | 0.01 Da |
| `tof` | 15.0 ppm | 0.05 Da |
| `ion_trap` | 0.5 Da | 0.5 Da |
| `triple_quad` | 0.7 Da | 0.7 Da |

## Configuration reference

| Variable | Default | Effect |
|---|---|---|
| `MSMCP_ALLOWED_ROOT` | process working directory | Directory every file-reading tool is confined to |
| `MSMCP_MAX_FILE_SIZE_BYTES` | 500 MiB | Per-file size ceiling (enforced on inflated bytes for gzip/zlib) |
| `MSMCP_MAX_SPECTRA` | 1000 | Spectra a single request may process |
| `MSMCP_MAX_IMZML_PIXELS` | 262144 | imzML pixel ceiling checked before yielding spectra |
| `MSMCP_LIBRARY_VALIDATION_MODE` | `cached` | `cached` receipt reuse + first-record probe, or `strict` full pre-dispatch validation |
| `MSMCP_LIBRARY_VALIDATION_CACHE` | user cache directory | Local content-bound validation-receipt cache |
| `MSMCP_LIBRARY_FALLBACK` | `refuse` | `refuse` rejects unsupported library formats; exact `synthetic` opts into the labelled demo library |
| `MSMCP_MAX_REFERENCES` | 128 | Maximum live server-side data references |
| `MSMCP_MAX_TOTAL_BYTES` | 512 MiB | Total payload bytes held by the reference store |
| `MSMCP_REFERENCE_TTL_SECONDS` | 3600 | Reference lifetime (`0` disables expiry) |
| `MSMCP_JOB_DB` | unset | Optional local SQLite path for durable job records; default is in-process |
| `MSMCP_EMBEDDING_BACKEND` | `real` | `real` requires real inference; `mock` enables test/dev-only stand-ins |
| `MSMCP_DREAMS_CKPT` | unset | Path to a pre-provisioned local DreaMS checkpoint for offline inference |
| `MSMCP_LSM_MS2_CKPT` | unset | Path to a bring-your-own LSM-MS2 checkpoint (upstream weights unavailable) |
| `MSMCP_LSM_MS2_ALLOW_UNSAFE` | unset | `1` explicitly opts into unsafe full-pickle checkpoint loading |

Instrument-class defaults (`generic`, `orbitrap`, `tof`, `ion_trap`,
`triple_quad`) are per-call assumptions, not server environment settings; the
response states the applied values and their source.

## Security notes

- MSMCP is a **local stdio server**. Anyone who can drive the LLM host can
  drive the server; never expose it as a network service.
- All file-reading tools enforce a single allowed root, symlink resolution, file
  and inflated-size ceilings, and bounded spectrum/reference limits. Boundary
  failures return typed structured errors without echoing raw input paths.
- The server stores no credentials and makes no network calls during normal
  operation. Optional model backends are the only network-capable tools and are
  marked `openWorldHint: true`; checkpoint loading trusts the file you point at
  (unsafe pickle loading is refused unless explicitly opted in).
- Hardware/instrument control is out of scope and will not be added here.

To report a vulnerability, use GitHub private vulnerability reporting (see
[`SECURITY.md`](SECURITY.md)).

## Known limitations & roadmap

- Search is exhaustive and linear in library size; rankings are similarity
  candidates, not identifications or calibrated significance.
- SQLite libraries must be checkpointed and sidecar-free; optional imaging,
  Numpress, RDKit and ML backends require their extras and are not part of the
  core offline install.
- Matching-algorithm alternatives (product-priority greedy / optimal
  assignment) are measured and deferred to a future versioned scoring revision
  (`VALIDATION_MATCHING_59.md`, `docs/science/matching-policy-decision-59.md`);
  production scoring is unchanged.
- MassFlow reader migration is deferred pending an upstream additive raw-reader
  API (`docs/massflow-reader-parity-10.md`); MSMCP keeps its own mzML/MGF
  readers.
- MCP Tasks are deferred pending official Python SDK `tasks/*` dispatch; LSM-MS2
  weights remain unavailable upstream.
- Calibrated significance/FDR requires independent datasets and a prespecified
  protocol; it is not claimed (`docs/science/independent-dataset-validation-protocol-17-12-51.md`).
- Analytical Data Exchange adoption is deferred; use existing MCP responses and
  straightforward JSON (`docs/science/analytical-data-exchange-152-deferral.md`).
- The public MCP Registry entry awaits owner interactive publication; the
  `1.2.0` candidate manifest and steps are in
  [`docs/registry-publication-1.2.0.md`](docs/registry-publication-1.2.0.md).

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for scope and acceptance criteria,
[`docs/evidence-and-interpretation.md`](docs/evidence-and-interpretation.md)
for result meaning, [`SCIENTIFIC_VALIDATION.md`](SCIENTIFIC_VALIDATION.md) for
per-capability evidence status, and [`DEVELOPING.md`](DEVELOPING.md) for
internals and the development gate.

---

*MIT License — Copyright (c) 2026 Eric Janusson.*
