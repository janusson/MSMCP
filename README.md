# MSMCP

<!-- mcp-name: io.github.janusson/msmcp -->

**A Model Context Protocol server that turns mass spectrometry into a first-class tool for agentic AI workflows — without ever stuffing spectral data into a context window.**

> **Status.** `1.1.0` is the current release on PyPI and GitHub Release (tag `1.1.0`, commit `4f5a89eb5cbcf9400c8c194c76158c62c77f40fa`). Its validated MCP Registry manifest (`server.json`) is ready; the public MCP Registry entry awaits owner interactive publication. The repository is in maintenance/feature-freeze mode. See `RELEASE_READINESS.md` for final evidence and limitations. `make lint`, `make test` and
> `make eval` run the same gate as CI.
>
> **Read this before trusting a number.** Search returns ranked similarity candidates
> and computes no production p/q values. The omission is deliberate: permuted spectra
> cannot establish wrong-compound calibration. Restoration conditions are in
> [`VALIDATION_SIGNIFICANCE.md`](VALIDATION_SIGNIFICANCE.md), and
> `tests/test_significance_safety.py` fails CI if the old behaviour is reintroduced.
> For score meaning, QC interpretation and provenance, see
> [`docs/evidence-and-interpretation.md`](docs/evidence-and-interpretation.md).
>
> **Boundary.** Local, offline, self-contained core. Ships no library data, downloads none,
> contacts no hosted service, and makes no network calls during core operation
> (stdio transport, local files). The optional foundation-model embedding
> backends (`dreams` / `lsm-ms2`) are not part of the core and may download model
> weights from upstream on first use unless a local checkpoint is provisioned
> (`MSMCP_DREAMS_CKPT` / `MSMCP_LSM_MS2_CKPT`). Interoperability boundaries with
> MassFlow, ChromaMCP and MassPilot are documented in
> [`docs/interop-boundaries.md`](docs/interop-boundaries.md).

MSMCP exposes exact-mass validation, adduct and isotope chemistry, spectral similarity scoring (classical *and* foundation-model embeddings), quality control, and asynchronous spectral library search to any LLM client that speaks the [Model Context Protocol](https://modelcontextprotocol.io).

Large acquisitions never enter the conversation: spectra are parsed into **server-side data references**, so an agent can hand a 100,000-peak spectrum to the next tool as a short `ptr:spectrum:…` string, with structured **provenance** attached to every derived result.

[![Website: msmcp.dev](https://img.shields.io/badge/website-msmcp.dev-9B5DE5)](https://msmcp.dev)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Package manager: uv](https://img.shields.io/badge/uv-managed-9B5DE5?logo=astral&logoColor=white)](https://docs.astral.sh/uv/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Citation metadata: [CITATION.cff](CITATION.cff). Cite the exact release tag or commit you used; the project has no DOI.


**Run it without an AI client.** The [offline workflows](examples/README.md) drive the real MCP stdio server with synthetic inputs. They cover exact-mass checks, a server-side spectrum reference, cosine ranking, and acquisition QC. Use the optional JSON export to inspect tool responses and their provenance. The [professional portfolio](https://ericjanusson.ca/projects/#msmcp) explains the design in context.

---

## Table of contents

1. [The problem: the Dark Metabolome meets the context window](#the-problem-the-dark-metabolome-meets-the-context-window)
2. [The solution: an MCP adapter with a data-reference store](#the-solution-an-mcp-adapter-with-a-data-reference-store)
3. [What you can ask it](#what-you-can-ask-it)
4. [Server-side data references](#server-side-data-references)
5. [How async dispatch solves execution timeouts](#how-async-dispatch-solves-execution-timeouts)
6. [Architecture](#architecture)
7. [Try it in 60 seconds](#try-it-in-60-seconds)
8. [Connecting an LLM client](#connecting-an-llm-client)
9. [An agent working through MSMCP](#an-agent-working-through-msmcp)
10. [Tool reference](#tool-reference)
11. [Instrument classes](#instrument-classes)
12. [Supported input formats](#supported-input-formats)
13. [Glossary](#glossary)
14. [Provenance](#provenance)
15. [Known limitations & roadmap](#known-limitations--roadmap)
16. [Security notes](#security-notes)
17. [Configuration reference](#configuration-reference)

For the full design — scope boundaries, layer rules, and the acceptance
criteria (v1.0 and v1.1) — see **[ARCHITECTURE.md](ARCHITECTURE.md)**. For
internals, testing, and the repository layout, see **[DEVELOPING.md](DEVELOPING.md)**.

---

## The problem: the Dark Metabolome meets the context window

Untargeted metabolomics is a data-volume problem wrapped around a chemistry problem. A single LC–MS/MS run produces thousands of spectra and **easily more than 100,000 peaks**; reference libraries contain **hundreds of thousands of spectra**. Even a 1M-token context window cannot hold one unfiltered run — and pasting raw peak lists into a prompt is the worst possible use of it: token burn, truncated spectra, and a standing invitation to hallucinate molecular identifications.

Worse, the chemistry itself is largely unknown. In untargeted studies, the overwhelming majority of detected features routinely lack confident structural annotation — the **Dark Metabolome**: the vast chemical space that instruments detect but reference databases do not yet name. Identifying anything in it demands:

- **Exact-mass rigor** — rejecting plausible-sounding but physically impossible proposals (ppm validation, isotope arithmetic);
- **Similarity at scale** — scanning huge libraries with classical peak matching *and* learned embeddings that generalise to spectra never seen before;
- **Statistically honest scoring** — similarity ranking today; validated discovery statistics require independent calibration and are not currently claimed.

MSMCP makes deterministic calculations; statistical interpretation still depends on validated assumptions. **LLMs should reason about evidence, not manufacture it.**

## The solution: an MCP adapter with a data-reference store

MSMCP is a thin adapter between an LLM host and a stack of analytical engines:

- **Transport layer** — an [MCPServer](https://github.com/modelcontextprotocol/python-sdk) speaking JSON-RPC over stdio, launched as a child process by the LLM host. All diagnostics are logged to stderr; stdout carries only MCP framing.
- **Ingestion layer** (`src/msmcp/ingest.py`) — one dispatcher and one canonical output type. MSMCP's core readers handle mzML/MGF without MassFlow. Optional imzML imaging uses the lowercase `massflow` distribution via the `imaging` extra, not the separate analytical `MassFlow` engine.
- **Analytical engines** — pure, deterministic, unit-tested Python modules under `src/msmcp/tools/` that perform the actual science: exact-mass arithmetic, adduct shifts, isotope annotation, ppm validation, cosine scoring, QC metrics, and chunked library scanning.
- **Data-reference store** (`src/msmcp/state/`) — a bounded, thread-safe registry of scientific payloads that stay on the server. This is what lets an agent hand a 100,000-peak spectrum to the next tool as a 30-character string.
- **Provenance** (`src/msmcp/provenance.py`) — immutable, structured records attached to every derived object: which operation, which parameters, which file (with reader backend and digest), which parent references, which software and model versions.
- **Model adapters** — a pluggable `SpectralEmbedder` interface (`src/msmcp/models/`) behind which spectral foundation models (DreaMS, LSM-MS2) plug in without touching the tool layer. Optional: core MSMCP never requires model weights.
- **Execution** (`src/msmcp/execution/`) — long-running work goes through a `JobExecutor` interface. v1.0 ships a local asyncio implementation; the server does not know or care whether the backend is a thread pool, a process pool or an orchestrator.

The server holds only bounded, TTL-limited state: registered data references and job records. The division of labour is explicit: **the LLM plans, the tools compute, the store remembers.**

## What you can ask it

MSMCP turns a conversation into an interface to your mass-spectrometry data. You
ask in plain language and the agent picks the tools; the questions it is built
for are these:

| Ask… | What happens | Tools it uses |
|---|---|---|
| "What's in this acquisition, and does it look healthy?" | Summarise a run and inspect its descriptive QC metrics | `load_mzml_summary`, `generate_qc_summary` |
| "Which MS2 spectra are in this run, and which should I search?" | An index of the run's spectra — index, MS level, retention time, precursor m/z, peak count — to choose a query | `list_spectra` |
| "Pull up the MS2 spectrum at index 12 and describe it." | Read one spectrum server-side and report its peaks | `load_spectrum`, `summarise_reference` |
| "I think this feature is caffeine — does the chemistry hold up?" | Check the adduct, isotope envelope and precursor mass error | `predict_adduct_offset`, `annotate_isotopes`, `validate_precursor` |
| "Is my measured precursor consistent with this formula?" | A ppm mass-error gate: pass or reject | `validate_precursor` |
| "How similar are these two spectra — and what is unexplained?" | Cosine similarity, plus the query peaks with no match | `compute_cosine` |
| "Search this spectrum against my spectral library." | Similarity-ranked candidates; no p-values, q-values, or calibrated error-rate claim | `search_library`, `check_search_status` |
| "Are these two runs comparable under my declared tolerances?" | Separate mass, retention-time and acquisition-context evidence with explicit intervals, calibration/alignment fits and held-out validation; no composite score | `assess_acquisition_comparability` |

The point is not that the agent *knows* the chemistry. It is that every answer
comes from deterministic, unit-tested computation, and every answer carries
provenance you can trace back to the input file.

## Server-side data references

A **`DataReference`** is a compact, opaque handle to science that stays on the server:

```
ptr:spectrum:9f3c1a4e7b2d...
```

The flow is what keeps spectral data out of the context window:

```text
load_spectrum(file_path="run42.mzML", spectrum_index=0)
  -> {"reference": "ptr:spectrum:9f3c…", "n_peaks": 100000,
      "mz_range": [50.0, 2000.0], "tic": 1.7e9,
      "provenance": {"operation": "load_spectrum", …}}

search_library(spectrum_reference="ptr:spectrum:9f3c…",
               database_file="libraries/metabolomics.db")
  -> returns a job ID immediately; the peaks never left the server

release_reference(reference="ptr:spectrum:9f3c…")
  -> freed now instead of waiting for the retention period
```

The properties that make it safe to rely on:

- **Opaque and stable** — generated from `secrets.token_hex`. Never a Python `id()`, a memory address or a path. Stable for the reference's lifetime, never reused after release.
- **Metadata, never payload** — a reference describes its data (kind, shape, byte size, lifetime, provenance). Its serialised form cannot contain the peaks.
- **Immutable** — registration validates the payload against its kind and stores it with read-only buffers, so a caller that mutates its own array cannot change what a later tool reads.
- **Bounded** — `MSMCP_MAX_REFERENCES` (default 128) and `MSMCP_MAX_TOTAL_BYTES` (default 512 MiB) are enforced by **refusing** new registrations, never by evicting data someone still holds. A resource error must not become a wrong answer.
- **Expiring and releasable** — `MSMCP_REFERENCE_TTL_SECONDS` (default 3600; `0` disables) expires references lazily on access; `release_reference` frees them immediately and is idempotent.
- **Namespaced** — the store partitions references by namespace so one workflow cannot dereference another's data.

**What is not claimed:** MSMCP does not claim *zero-copy*. Registration takes one defensive copy to guarantee immutability, and PyArrow is not a dependency. The guarantee that is actually tested is that the payload is **never serialised through MCP/JSON** — which is the one that matters to an agent.

> **Migrating from the earlier “memory pointer” wording:** the job ID returned by `search_library` is an execution handle, not a data reference. Both remain: job IDs address *work in flight*, `DataReference`s address *data at rest*.

## How async dispatch solves execution timeouts

LLM hosts impose hard timeouts on tool calls — typically a minute or less. A library scan takes minutes. Naive synchronous tools therefore *guarantee* host-side timeouts.

MSMCP's dispatcher/poller split changes the failure model:

| Problem | The job executor's answer |
|---|---|
| Tool call exceeds the host timeout | `submit` returns in milliseconds; the scan continues on a worker thread via `asyncio.to_thread` |
| Server restarts mid-search | Default in-memory jobs are lost (reported as failed, never pending). Set `MSMCP_JOB_DB` to keep completed/failed/cancelled records in local SQLite; interrupted in-flight work is reported failed and never claimed as resumed. |
| Too many concurrent searches | A semaphore limits active job coroutines. A cancelled running job keeps its slot until its worker thread exits |
| Failure with no signal | The poller reports fixed recovery guidance or a generic internal error. The full diagnostic goes to server stderr |
| "Is it done yet?" | Status transitions (queued → running → completed/failed/cancelled) are queryable by job ID at any time |

Finished jobs are expired from the executor after a one-hour TTL, so a long-running server never accumulates unbounded state.

## Architecture

```mermaid
flowchart TD
    Client["LLM Client (any MCP host)"]

    subgraph MSMCP["MSMCP - MCPServer over stdio"]
        Transport["Transport: JSON-RPC over stdio"]
        ToolRouting["Tool routing: io · chem · similarity · qc · search"]
    end

    subgraph Ingest["Ingestion (ingest.py)"]
        MassFlow["Optional imaging massflow: imzML"]
        Readers["MSMCP readers: mzML · MGF"]
    end

    subgraph State["Server-side state (bounded, TTL)"]
        Refs["Data references: ptr:spectrum:..."]
        Executor["JobExecutor: submit · status · cancel"]
        Prov["Provenance records"]
    end

    subgraph Models["Spectral foundation models (optional)"]
        Embedders["SpectralEmbedder: DreaMS · LSM-MS2"]
    end

    Client -->|MCP stdio| Transport
    Transport --> ToolRouting
    ToolRouting --> Ingest
    ToolRouting --> Refs
    ToolRouting --> Executor
    ToolRouting --> Prov
    ToolRouting -->|embed_spectrum| Embedders
```

**Separation of concerns in one sentence:** the transport marshals requests, the ingestion layer picks a reader, the tool modules implement the analytical engines, the reference store owns data at rest, the executor owns work in flight, and provenance records how each result was produced — no layer reaches into another's internals.

## Try it in 60 seconds

Prerequisites: [uv](https://docs.astral.sh/uv/) and Python 3.13 (managed automatically via `.python-version`).

```bash
# 1. Clone and sync (creates the venv, installs runtime + dev dependencies)
git clone <repository-url> msmcp && cd msmcp
uv sync --extra dev --locked   # --locked fails rather than silently re-resolving

# 2. Launch the server on stdio, then connect a host (see the next section).
#    The remaining commands are the same local gate CI runs.
uv run msmcp        # start the MCP server (Ctrl-C to stop)
uv run ruff format --check .   # CI runs this first; `make lint` does too
uv run ruff check .
uv run mypy
uv run basedpyright
uv run pytest       # fast unit suite (the eval notebook is deselected)

# 3. Or run the whole pipeline — sync, format, lint, unit tests, eval notebook, repomix pack
make all
```

### Install from PyPI or an offline wheelhouse

The published package is `msmcp==1.1.0` (Python 3.13+). Run the console script on
stdio without cloning:

```bash
uvx --from msmcp==1.1.0 msmcp       # run without installing
# or install it as a tool:
uv tool install msmcp==1.1.0
msmcp
```

For an air-gapped/onsite machine, build a wheelhouse on a connected machine with
the same Python 3.13+ OS and architecture, transfer it, and install with
`pip --no-index --find-links wheelhouse`. The verified procedure, registry
manifest status, deployment handoff and container assessment are in
[docs/distribution.md](docs/distribution.md) and
[docs/deployment-handoff-issue19.md](docs/deployment-handoff-issue19.md).
The core server makes no runtime network calls and needs no credentials. The
optional ML extras are separate: `dreams` downloads its checkpoint from upstream
on first use unless `MSMCP_DREAMS_CKPT` points at a pre-provisioned local file,
and `lsm-ms2` requires a local checkpoint via `MSMCP_LSM_MS2_CKPT`.

The repository ships a **synthetic worked example**, so you can see a real
library search without sourcing any data of your own. The core installation
supports mzML/MGF; install `uv sync --extra imaging` from the source checkout only
if you need the optional imzML importer. Do not install that extra in the same
environment as the analytical MassFlow engine, which shares the distribution name.

- `examples/caffeine_library.msp` — a 5-compound MSP/NIST text library.
- `examples/caffeine_spectrum.mgf` — one MS2 spectrum whose peaks duplicate the
  caffeine record, so the top hit is deterministic.

These are fabricated demonstration spectra, not measured data: the example
exercises the search mechanics, not a chemical identification. (MGF libraries
are read too, through the same `LibraryProvider` interface.)

Connect your MCP host — Zed is already configured by this repository's
`.zed/settings.json`; for other hosts see [Connecting an LLM
client](#connecting-an-llm-client) — then ask the agent:

> Load `examples/caffeine_spectrum.mgf` and search it against
> `examples/caffeine_library.msp` with `instrument_class="orbitrap"`.

You should get a **REAL LIBRARY — READ FROM DISK** banner with caffeine ranked
first by similarity. This fabricated example demonstrates mechanics only; search
significance is uncalibrated and the result is not a compound identification:

| Rank | Compound | Score  | Precursor m/z | Formula   | Context |
|------|----------|--------|---------------|-----------|---------|
| 1    | Caffeine | 1.0000 | 195.0877      | C8H10N4O2 | matched |

The query is MS2 with precursor m/z 195.0877 and positive polarity, so the
declared precursor tolerance is applied and the record is context-matched. An
MS1 query, or an MS2 query whose precursor conflicts with the reference, is not
reported as a library match.

`uv` is the canonical tool — every command runs through it:

| Task | Command |
|---|---|
| Sync environment | `uv sync --extra dev --locked` |
| Format | `uv run ruff format .` |
| Lint | `uv run ruff format --check .` · `uv run ruff check .` · `uv run mypy` · `uv run basedpyright` |
| Test | `uv run pytest` |
| Evaluate end to end | `uv run pytest tests/test_eval_notebook.py -m eval -s -q` |
| Validate similarity (opt-in) | `make validate-similarity` (needs `MSMCP_VALIDATION_DATA`) |
| Run the server | `uv run msmcp` |

The `Makefile` wraps these into one pipeline: `make lint`, `make test`, `make eval`, and `make all` (sync → format → lint → unit tests → evaluation notebook → repomix pack). Every target depends on `install`, so `make all` works from a fresh clone without a separate sync step. `make test` deliberately omits the evaluation notebook — that is `make eval` — to keep the inner loop at a few seconds.

Two optional layers are maintained alongside the gate: `.github/dependabot.yml` opens weekly lockfile and GitHub Actions updates (and delivers security advisories), and `.pre-commit-config.yaml` runs `detect-secrets` on commit if you install it with `uvx pre-commit install`. Ad-hoc vulnerability scanning of the resolved environment is `uvx pip-audit --path .venv/lib/python3.*/site-packages`.

Re-run `uv sync --extra dev` (without `--locked`) after changing `pyproject.toml`; that regenerates `uv.lock`, which is committed and is what CI and `make install` sync to. The optional `repomix` pack (Node-based) is run as `repomix --style xml --output repomix-output.xml`.

## Container image (pre-release packaging)

The repository includes a hardened `Dockerfile` for local packaging checks. It
uses the committed `uv.lock` with `uv sync --frozen --no-dev` at build time,
runs as non-root UID/GID `10001:10001`, keeps application code and dependencies
read-only, executes the installed `/app/.venv/bin/msmcp` entry point directly
(no runtime resolver), and keeps the server on its stdio transport with no
network service or runtime credentials. Qualify it with:

```bash
python3 validation/container_qualification.py --image msmcp:local
```

The representative hardened invocation mounts acquisitions read-only, disables
networking, drops capabilities and uses a read-only root filesystem with a
temporary `/tmp`:

```bash
docker build -t msmcp:local .
docker run --rm -i \
  --read-only --tmpfs /tmp --network none --cap-drop ALL \
  --security-opt no-new-privileges \
  -e MSMCP_ALLOWED_ROOT=/data \
  -v "$PWD/examples:/data:ro" \
  msmcp:local
```

When using the worked example above with this container, ask MSMCP to load
`/data/caffeine_spectrum.mgf` and search it against
`/data/caffeine_library.msp`; the container sees the mounted directory at
`/data`, not at the checkout's `examples/` path.

This image is an optional local packaging starting point, not a published
release, registry entry or air-gap installation path: `uv sync --frozen` resolves
from an index at build time. The MCP Registry manifest advertises only the PyPI
package; see [docs/distribution.md](docs/distribution.md) for the container
decision and offline wheelhouse procedure.

## Scientific validation

MSMCP keeps its *scientific* claims, its software tests and its identification confidence as separate things, and documents the evidence for each:

- [`SCIENTIFIC_VALIDATION.md`](SCIENTIFIC_VALIDATION.md) — per capability: the claim, the evidence, the tolerances and their justification, and an explicit **VALIDATED / PARTIAL / NOT VALIDATED** status. Isotopes and mzML ingestion are validated against independent references; **similarity is PARTIAL**; **statistical significance/FDR is NOT VALIDATED**.
- [`VALIDATION_SIMILARITY.md`](VALIDATION_SIMILARITY.md) — one bounded experiment comparing MSMCP's scorer against `matchms` on a pinned MassBank release and measuring library recovery on held-out spectra, with its limitations stated plainly.

`make validate-similarity` runs that experiment **opt-in**: it needs the external dataset (`MSMCP_VALIDATION_DATA`) and supplies `matchms` for the one command, so neither the runtime nor the fast test suite depends on it. With no dataset it skips cleanly and downloads nothing.

For a core-only runtime install from the source checkout, use `uv sync` (or `pip install .`). To enable imzML, use `uv sync --extra imaging` (or `pip install '.[imaging]'` from the checkout). To run the optional imaging integration tests, install both extras with `uv sync --extra dev --extra imaging` and run `uv run --extra imaging pytest tests/test_ingest.py`; otherwise those tests skip. The `msmcp` distribution is published on PyPI; the current release is `1.0.4` (`uv tool install msmcp==1.1.0`).

## Connecting an LLM client

MSMCP is a child-process MCP server. Any host that supports stdio MCP servers can spawn it with `uv run msmcp` from the project root.

Example configuration for **Zed** (`.zed/settings.json`):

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

`command`/`args` is the current Zed schema; the older nested `command: {path, args}` object is rewritten on load by Zed's 2025-11-25 settings migration.

## An agent working through MSMCP

```text
User:    "What's in run42/experiment.mzML? Then search it."

Agent:   load_spectrum(file_path="run42/experiment.mzML", spectrum_index=0)
  → {"reference": "ptr:spectrum:9f3c…", "format": "mzML",
     "n_peaks": 842, "mz_range": [50.0, 900.1], "tic": 4.1e7,
     "provenance": {"operation": "load_spectrum", …}}

Agent:   summarise_reference(reference="ptr:spectrum:9f3c…")
  → "Spectrum #0 | MS2 | RT: 2.00 min … Top 10 peaks …
     Provenance: load_spectrum … source: run42/experiment.mzML"

Agent:   search_library(spectrum_reference="ptr:spectrum:9f3c…",
                        database_file="libraries/metabolomics.msp",
                        scoring_method="dreams")
  → "Job ID: 362c0267… (the peaks never entered the conversation)"

Agent:   check_search_status(job_id="362c0267…")
  → "🔄 Running — scanning the spectral library …"

Agent:   check_search_status(job_id="362c0267…")
  → "## Spectral Library Search Results …
     SIGNIFICANCE UNCALIBRATED
     | Rank | Compound | Score | Precursor m/z | Formula | …"

Agent:   validate_precursor(theoretical_mass=194.0804, experimental_mass=194.0831)
  → "VALIDATION REJECTED
     Mass error:        13.91 ppm
     Instrument class:  generic (precursor tolerance 5.0 ppm)
     … This is physically invalid for the hypothesised compound under the
     generic class assumption. Reconsider the molecular formula, adduct
     assignment, or instrument calibration."

Agent:   release_reference(reference="ptr:spectrum:9f3c…")
  → "Released. The stored peaks are no longer available."

Agent:   "The top hit is caffeine, but the precursor mass error (13.91 ppm)
         fails validation — likely a sodiated adduct. Let me check…"
```

The agent carries references, job IDs and verdicts — never spectra.

> **Note on this walkthrough:** the *query* spectrum is genuinely read from `experiment.mzML`. The **library** depends on the path: an MSP/NIST-style text library (`.msp`, `.msp.gz`), an MGF library (`.mgf`, `.mgf.gz`), or a SQLite peak store (`.sqlite`, `.db`) is read from disk through the same security boundary as the query. A path in any other format is **refused** — MSMCP will not answer a real search from a fabricated library, because a plausible hit table is worse than an error. To run the deterministic demonstration library on purpose, set `MSMCP_LIBRARY_FALLBACK=synthetic`; the report and provenance then say so, seeded from the path's *file name* so the same fixture yields the same library in every checkout. Either way the dispatch reply and the final report carry a banner naming which library answered the query, ahead of any hit table. Treat the hits as scoring results, never as identifications. See *Known limitations & roadmap*.

An MGF library's `NAME` is a source-supplied candidate label. The reader
retains `NAME` and `TITLE` as spectrum metadata; when `NAME` is absent the
display label falls back to `TITLE`, then to the record index.

## Tool reference

Sixteen tools are exposed to the model: compact Markdown (or a single sentence) for human/LLM reading, and structured objects for data references, chromatograms and comparability evidence.

| Tool | Module | Purpose |
|---|---|---|
| `ping` | `tools/system.py` | Diagnostic health check |
| `load_mzml_summary` | `tools/io.py` | First-*N*-spectra text summary of a local `.mzML` file |
| `list_spectra` | `tools/io.py` | Index of a file's spectra — index, MS level, retention time, precursor m/z and peak count — for choosing one to load or search (`ms_level`/`min_peaks` filters, capped by `max_spectra`) |
| `load_spectrum` | `tools/io.py` | Parse one spectrum from any supported format and register it server-side; returns a `DataReference` plus metadata and provenance |
| `extract_chromatograms` | `tools/chromatograms.py` | One-pass structured TIC, BPC, and multiple XIC traces from a complete bounded mzML acquisition |
| `summarise_reference` | `tools/io.py` | Read a referenced spectrum back from server memory (no file re-read) |
| `release_reference` | `tools/io.py` | Free a reference immediately rather than waiting for expiry |
| `predict_adduct_offset` | `tools/chem.py` | Exact mass shift for 14 canonical adducts |
| `annotate_isotopes` | `tools/chem.py` | Exact isotope envelope (M … M+n) from a formula or SMILES; `isotopologues` sets the depth, so a halogen-rich formula's M+4 is reachable. Formula/SMILES input is capped at 4,096 characters and 10,000 atoms to bound exact expansion. |
| `validate_precursor` | `tools/similarity.py` | Mass-error gate at the instrument class's precursor tolerance (5.0 ppm for the default `generic` class) |
| `compute_cosine` | `tools/similarity.py` | Classical or real-embedding spectral similarity; each side may be inline peaks or a server-side reference (embeddings require real inference). Peak coordinates must be finite positive m/z and intensities finite non-negative values. The matching window comes from `ms2_tolerance`, or the instrument class when it is unset |
| `generate_qc_summary` | `tools/qc.py` | Descriptive QC metrics (TIC, spectrum counts, peak density and intensity distribution), diagnostic m/z matches, bounded acquisition-aware evidence (fragment-region observations, prior-MS1 isolation-window composition) and isolation-window metadata; no numeric noise floor, isolation purity or confidence claim |
| `assess_acquisition_comparability` | `tools/comparability.py` | Pure offline numerical tool for explicit mass/RT anchor pairs or residuals and paired acquisition profiles: separate calibration/alignment fits, held-out validation and comparability evidence with observed residual intervals; refuses insufficient or ill-conditioned evidence and produces no composite score |
| `search_library` | `tools/search.py` | Asynchronous similarity-ranked library search (job executor; classical or real-embedding scoring). MSP/NIST text, MGF and schema-compatible SQLite libraries are read from disk through the security boundary; an unsupported format is refused unless `MSMCP_LIBRARY_FALLBACK=synthetic` opts into the labelled demonstration library. The **query** is always real data. MS1/non-MS2 queries are refused; for MS2 queries the stated precursor, polarity, charge and adduct are checked before ranking, and only the tolerance actually applied is recorded. Candidates missing a field stay ranked but are labelled *unknown*. Statistical significance is uncalibrated: production search applies no significance filter and reports no p-values or q-values.
| `check_search_status` | `tools/search.py` | Poll a dispatched search by job ID. The report is delivered once; later polls return a short digest, and `full_report=True` re-requests it |
| `cancel_search` | `tools/search.py` | Cancel a pending or running search job |

**Library-search score failures:** Search requires every scorer result to be a finite
number in `[0, 1]`. A NaN, infinity, or out-of-range score fails the search
before a ranking, report, or search provenance can be returned; it is never
clamped, treated as a mismatch, or silently omitted. Valid scores of `0.0` and
`1.0` remain accepted.

**Signed learned embeddings:** Real embedding backends can produce signed vectors,
whose cosine can legitimately be negative. That raw cosine is not a valid
`[0, 1]` *library-search* score under the current contract. A negative cosine for
any eligible candidate fails the entire job, even if other candidates score
positively; it is not remapped or evidence of an analytical mismatch. A bounded
measurement with real DreaMS inference on a pinned MassBank slice
(`VALIDATION_SIGNED_EMBEDDING_103.md`) found 16.19 % negative query–reference
pairs and 100 % fragment-only query failure on its 200-query × 800-reference
sample; an explicit policy for signed-model cosine scores remains an owner
decision ([issue #103](https://github.com/janusson/MSMCP/issues/103)), and the
production contract is unchanged.

`load_spectrum` registers a reference and `search_library` creates a job. `release_reference` and `cancel_search` provide explicit lifecycle controls.

## Instrument classes

Several tools apply an experimental threshold: `validate_precursor`'s precursor
gate, `compute_cosine`'s and `search_library`'s m/z matching window, and
`generate_qc_summary`'s diagnostic-ion window. Each is resolved
from the `instrument_class` argument (default `generic`), which names a
documented profile in `src/msmcp/instruments.py`. For `search_library`, the
precursor gate is applied only when the query is MS2 and states a precursor;
the report and provenance say whether it was applied. Search has no significance
threshold; historical profile values are metadata only and are not applied:

| Class | Precursor gate | MS2 / diagnostic-ion window |
|---|---|---|
| `generic` (default) | 5.0 ppm | 0.02 Da |
| `orbitrap` | 5.0 ppm | 0.01 Da |
| `tof` | 15.0 ppm | 0.05 Da |
| `ion_trap` | 0.5 Da | 0.5 Da |
| `triple_quad` | 0.7 Da | 0.7 Da |

Accurate-mass classes express the precursor gate in ppm; unit-resolution
classes (`ion_trap`, `triple_quad`) use a Da window, because a ppm gate shrinks
below one nominal mass at a few kDa and is meaningless on an instrument that
cannot resolve fractions of a nominal mass. The older profile's FDR threshold
and small-library floor do not affect production search; significance is
uncalibrated. See [VALIDATION_SIGNIFICANCE.md](VALIDATION_SIGNIFICANCE.md).

The class and the values actually applied are always stated in the result: in
the report body for `validate_precursor`, `compute_cosine` and
`generate_qc_summary`, and in `Provenance.parameters` for `search_library`. An
explicit `ms2_tolerance` on `compute_cosine` overrides the class default, and
the response says which source the window came from. MSMCP parses stated MS
level, precursor m/z, polarity, charge and isolation window from mzML/MGF, and
preserves declared mzML acquisition scopes (instrument configuration/components,
scan windows/settings, activation method/energy, scan start time/unit and source
references) in the spectrum and provenance without inventing missing fields (see
[docs/acquisition-context.md](docs/acquisition-context.md)). Those declarations
do not establish delivered instrument performance or calibration, so the
instrument class remains the stated assumption a result was produced under,
rather than a hidden property of the file.

## Supported input formats

The reader is chosen from the file extension; every reader produces the same spectrum type, so no tool needs to know the format.

| Format | Reader | Notes |
|---|---|---|
| `.mzML`, `.mzML.gz` | `msmcp.mzml` | dependency-free for plain/zlib arrays; MS-Numpress uses the optional `numpress` extra |
| `.mgf`, `.mgf.gz` | `msmcp.mgf` | strict: an unparseable peak line raises rather than being skipped |
| `.imzML` (+ `.ibd`) | optional imaging `massflow` | requires `uv sync --extra imaging`; pixel coordinates are preserved |
| `.raw`, `.d`, `.wiff`, `.mzXML` | — | recognised and refused, naming the vendor and suggesting MSConvert |

The optional imaging distribution `massflow` (0.1.x; `uv.lock` pins 0.1.3, published 0.1.4 is the current imaging release) exposes `massflow.data_manager.MSDataManagerImzML`. It is unrelated to the analytical `MassFlow` engine, despite sharing a distribution name; keep them in separate environments. The `imaging` extra retains the existing imzML importer. It does not add an analytical-engine integration or zarr/HDF5 input support. Core mzML/MGF behavior is independent of both projects. Analytical MassFlow `main` (`cd1bbc8`) still filters mzML to MS2, omits `InstrumentContext` and lacks MSMCP's security boundary; MSMCP therefore keeps its own readers. See [docs/massflow-interop.md](docs/massflow-interop.md) for the dated probe, migration/fallback assessment and upstream handoff.

Without the extra, imzML reads raise `MissingDependencyError` with source-install guidance rather than fabricating spectra. `ping` still reports `status="ok"`; its legacy `massflow_available` and `massflow_version` fields inventory installed distribution metadata only and do not verify the imaging importer or analytical engine. At the MCP boundary, known domain failures (including missing optional dependencies) return fixed recovery guidance; unexpected failures return a generic tool error, while diagnostics remain in server stderr logs.

Two imaging-backend behaviours are worth knowing; the import is lazy and neither occurs during core startup or `ping`:

- Importing MassFlow's data manager **reconfigures the root logger to write to stdout**, which would corrupt the stdio JSON-RPC framing. `massflow_io` repoints those handlers at stderr on import, and a test asserts that no handler in the process targets stdout after a read.
- The same import **creates a `logs/` directory** in the working directory. That is library behaviour MSMCP cannot suppress; it is gitignored and documented rather than hidden.

MS-Numpress linear, positive integer (PIC), and short logged float (SLOF) arrays
are decoded with the optional `pynumpress` package. Install it with `uv sync
--extra numpress`; Numpress followed by zlib compression is supported too.
Without the extra, the reader raises `MissingDependencyError`. Structural checks
and allocation bounds run before native decoding, including a Python
reconstruction of linear's signed 64-bit predictor, which a long stream of
individually valid residuals can otherwise overflow; malformed data is reported
as `MalformedFileError`. See [docs/numpress-qualification.md](docs/numpress-
qualification.md) for the qualification evidence and the opt-in native probe.

The mzML reader normalizes scan start times to minutes from an explicit second or minute unit (`unitAccession` or `unitName`) and retains the source value and unit on each parsed spectrum. It refuses absent, unsupported, or contradictory scan-time units and unequal decoded m/z and intensity arrays. A disagreement between paired decoded arrays and `defaultArrayLength` remains a warning.

## Glossary

Plain-language definitions of the terms this document uses. Everything here is
standard mass-spectrometry or MCP vocabulary; the list exists so a reader from
either side — chemistry or agent tooling — is not stopped by the other side's
jargon.

| Term | Meaning |
|---|---|
| **MCP** (Model Context Protocol) | An open protocol (JSON-RPC over stdio here) by which an LLM host launches and calls a tool server. |
| **Host / client** | The application driving the model and spawning the MCP server as a child process (e.g. Zed). |
| **Tool call** | One function the model invokes on the server, with typed arguments and a text result. |
| **Data reference** | An opaque token (`ptr:spectrum:…`) standing in for data held on the server, so spectra never enter the conversation. |
| **Job ID** | A handle for long-running work in flight; poll it with `check_search_status`. Distinct from a data reference (data at rest). |
| **Provenance** | The structured record attached to a result: operation, parameters, source file (with digest) and software versions. |
| **m/z** | Mass-to-charge ratio — the x-axis of a mass spectrum. |
| **MS1 / MS2** | A survey scan (all ions) / a fragmentation scan of a chosen precursor. Library search compares MS2 spectra. |
| **Precursor ion** | The ion selected for fragmentation in an MS2 scan. |
| **Adduct** | The ionised form of a molecule, e.g. `[M+H]+`, `[M+Na]+`; it shifts the observed m/z. |
| **Monoisotopic mass** | The mass using the most abundant isotope of each element (the M peak). |
| **M, M+1, M+2, …** | The isotope envelope: peaks one, two, … neutrons heavier than M. Annotated to M+2 by default; a halogen-rich formula carries its signal in M+2 and M+4. |
| **ppm error** | Mass error in parts per million; MSMCP's default precursor gate is 5.0 ppm (class-dependent). |
| **Cosine similarity** | A 0–1 score for how well two spectra's matched peaks agree; 1.0 means the matched peaks account for all intensity in both. |
| **Spectral library** | A collection of reference spectra to search against; MSMCP reads MSP/NIST-style text (`.msp`, `.msp.gz`), MGF (`.mgf`, `.mgf.gz`), and SQLite peak stores (`.sqlite`, `.db`). |
| **MSP / NIST text** | The plain-text interchange format most public libraries ship as. |
| **imzML** | An open format for mass-spectrometry **imaging** data; MSMCP reads it with the optional imaging `massflow` extra. |
| **p-value / q-value / FDR** | Statistical significance and false-discovery-rate concepts. MSMCP does not currently report calibrated search significance. |
| **Decoy** | A constructed non-matching spectrum sometimes used to estimate a null background; the retained experimental decoy helpers are not used for production search. |
| **Embedding / foundation model** | A learned vector representation of a spectrum; optional, and requires real model weights. |
| **Instrument class** | A named assumption set (orbitrap, tof, ion_trap, …) that supplies the default thresholds a scan applies. |
| **Allowed root** | The single directory subtree every file-reading tool is confined to. |

## Provenance

Every significant object MSMCP derives carries a structured, immutable provenance record:

```json
{
  "operation": "load_spectrum",
  "created_at": "2026-09-21T17:24:18.809783+00:00",
  "parameters": {"spectrum_index": 0, "source_format": "mzML", "reader_backend": "msmcp.mzml"},
  "sources": [{"path": "run42.mzML", "format": "mzML", "backend": "msmcp.mzml",
               "size_bytes": 84213, "digest": "sha256:5b1f…"}],
  "parents": ["ptr:spectrum:9f3c…"],
  "model": null,
  "software": {"name": "msmcp", "versions": {"python": "3.13.7", "msmcp": "1.0.2", "numpy": "2.3.4"}}
}
```

A search result can therefore answer, mechanically: which query reference, which file and which reader produced it, with which scoring method and parameters, under which software versions — and, for embedding-scored work, which model and checkpoint. `load_spectrum` and `extract_chromatograms` require a complete SHA-256 content digest of sources up to the configured file-size policy (`MSMCP_MAX_FILE_SIZE_BYTES`, 500 MiB by default); other provenance capture uses a 64 MiB digest budget, and larger files report `digest: null` rather than silently omitting the field. A digest establishes byte-level content identity; it is not a cryptographic attestation of who produced the file. Optional distributions appear only when installed; a `massflow` version does not prove the imaging backend was imported or used. The per-source `backend` records the actual reader.

It is deliberately not a provenance framework: no graph, no query language, no storage. Records travel with the objects they describe.

### Example: exact-mass chemistry

```text
LLM calls: predict_adduct_offset(adduct_string="[M+H]+")
→ "Adduct: [M+H]+
   Polarity: positive
   Charge state: +1
   Exact mass shift (Δ): +1.007276 Da
   m/z offset for neutral M: M + 1.007276 Da"

LLM calls: annotate_isotopes(identifier="C6H12O6")
→ "Monoisotopic mass: 180.0634 Da
   | M   | 180.0634 | 1.0000 |
   | M+1 | 181.0668 | 0.0686 |
   | M+2 | 182.0680 | 0.0143 |"

LLM calls: validate_precursor(theoretical_mass=180.0634, experimental_mass=180.0628)
→ "VALIDATION PASSED
   Mass error:        3.33 ppm
   Instrument class:  generic (precursor tolerance 5.0 ppm)"
```

The isotope envelope is the exact multinomial expansion of each element's
isotopes, not a first-order approximation.  That is what makes a halogen-rich
formula correct: chlorine and bromine have no single-neutron isotope, so their
signal sits in M+2 and M+4, and raising `isotopologues` reveals the M+4 peak a
C/H/N/O compound never has.

Hallucinated adducts (e.g. `[M+H2O]+`) are explicitly rejected with the list of supported ionisation pathways, rather than silently producing plausible-looking numbers.

SMILES → formula conversion requires RDKit (`uv sync --extra chem`). If RDKit is unavailable or rejects the input, `annotate_isotopes(is_smiles=True)` fails closed; it never treats a SMILES string such as `CO` as a formula. Explicit formula input (for example `C6H12O6`, with `is_smiles=False`) works in the core installation without RDKit.

Adduct shifts use a single neutral-atom composition convention: the mass change in neutral atoms is corrected once by subtracting the signed net charge times the electron mass. The reported m/z offset divides by `|z|`. Electron binding/ionisation energies are neglected in this mass convention.

### Example: spectral similarity (classical → embeddings)

```text
LLM calls: compute_cosine(
    query_peaks=[[110.07, 40.0], [120.08, 100.0], [136.08, 60.0]],
    reference_peaks=[[110.07, 40.0], [120.08, 100.0], [136.08, 60.0], [500.10, 55.0]],
    scoring_method="dreams"
)
→ "Cosine Similarity (DreaMS): 0.8838
   Scoring method: DreaMS deep embedding (1024-d, L2-normalised)"
```

`scoring_method` accepts `"classical"` (greedy peak matching within a Da tolerance, with unmatched-peak reporting), `"dreams"`, or `"lsm-ms2"`. The embedding methods require real inference: if the corresponding model is unavailable in production, the tool raises `EmbeddingBackendUnavailable` rather than returning a value that looks learned. Embeddings matter for the Dark Metabolome: learned representations express *structural* similarity, so a spectrum with no library twin can still rank meaningfully against its nearest chemical neighbours — something raw peak alignment cannot do.

## Going deeper

Internals — the spectral foundation-model adapters (DreaMS, LSM-MS2, and the
test-only deterministic mocks), the `JobExecutor` interface, the testing and
linting story, and the full repository layout — live in
**[DEVELOPING.md](DEVELOPING.md)**, kept out of this document so it can stay the
user- and agent-facing story.

## Known limitations & roadmap

**Local spectral libraries.** `search_library` reads MSP/NIST-style text (`.msp`, `.msp.gz`), MGF (`.mgf`, `.mgf.gz`) and SQLite peak stores (`.sqlite`, `.db`). A SQLite library must be a checkpointed, sidecar-free `.sqlite` or `.db` file with the [supported spectra and peaks schema](docs/sqlite_schema.md). The provider opens the database read-only.

- **Search names which library answered it**: the **query** spectrum is genuine data, read from disk through the ingestion layer or dereferenced from the store, so a missing or malformed query fails loudly before dispatch. A library path in a readable format (MSP/NIST text, MGF or a compatible SQLite peak store: `.msp`/`.msp.gz`/`.mgf`/`.mgf.gz`/`.sqlite`/`.db`) is read from disk through the same `SecurityPolicy` as acquisitions — allowed root, size limit, read-only — and is refused with `PathEscapeError` if it resolves outside the allowed root. A path with no reader is refused before a job is dispatched; the synthetic library is a demonstration reachable only with `MSMCP_LIBRARY_FALLBACK=synthetic`, and the report then says so in a banner ahead of any hit table.
- **In-process job state (default)**: jobs live in server memory and do not survive a restart; the poller reports a lost job as failed rather than pending. Set `MSMCP_JOB_DB=/path/to/jobs.sqlite` to opt into the local `SqliteJobExecutor`: completed/failed/cancelled records survive restart until TTL, while interrupted in-flight jobs are reported `failed` with an explicit not-resumed message (work is never silently resumed). One live server process per database path.
- **MCP Tasks are not implemented by MSMCP**: installed `mcp` 2.3.0 exposes generic SEP-2133 extension hooks, but its core request/result dispatch excludes `tasks/*` and it bundles no Python receiver for the 2026-07-28 Tasks extension (`io.modelcontextprotocol/tasks`, whose reference package is TypeScript-only). MSMCP therefore retains `check_search_status`/`cancel_search` and does not invent a competing task protocol; `validation/mcp_tasks_readiness.py` is the repeatable SDK check. See [ARCHITECTURE.md](ARCHITECTURE.md) and `VALIDATION_EXECUTION_6_7.md`.
- **Readers MSMCP owns**: `.mzML`/`.mzML.gz` and `.mgf`/`.mgf.gz` are parsed by MSMCP itself without MassFlow. `.imzML` requires the optional imaging extra. Vendor formats are refused with conversion guidance. Interoperability boundaries with MassFlow, ChromaMCP and MassPilot are recorded in [docs/interop-boundaries.md](docs/interop-boundaries.md).
- **Acquisition context is descriptive.** Declared mzML scopes are preserved as raw source declarations without vendor inference; absent values stay absent and library entries without unified activation metadata stay labelled unknown.
- **QC acquisition evidence is bounded, not confidence.** No numeric noise floor, SNR or isolation purity is estimated without a declared background/transmission model; fragment-region observations, diagnostic coincidence and observed other-window occupancy are reported separately with their limits. See [docs/evidence-and-interpretation.md](docs/evidence-and-interpretation.md).
- **Calibration and comparability require explicit evidence.** `assess_acquisition_comparability` consumes explicit anchors, residuals and declared profiles, does not read files or mutate spectra, reports observed residual ranges rather than confidence intervals, and refuses insufficient or ill-conditioned evidence rather than returning a weak number.
- **Model adapters — DreaMS real, LSM-MS2 blocked upstream**: `DreaMSInferenceEmbedder` runs real transformer inference behind the `SpectralEmbedder` interface (install the `dreams` package from source; weights auto-download from upstream unless `MSMCP_DREAMS_CKPT` names a pre-provisioned local checkpoint). LSM-MS2 awaits a public weights release; its adapter activates via `MSMCP_LSM_MS2_CKPT`. Backend resolution is governed by `MSMCP_EMBEDDING_BACKEND` (`real` / `mock`). Neither is required for core MSMCP to run or to be tested; selecting `dreams` or `lsm-ms2` is disclosed as an optional network-accessing operation when no local checkpoint is configured.
- **Whole-slide images**: MassFlow materialises one placeholder per pixel when loading an imzML acquisition. MSMCP enforces `MSMCP_MAX_IMZML_PIXELS` (default 262,144, 512×512) before any spectrum is yielded, configurable above that only after benchmarking the target hardware; see [docs/massflow-interop.md](docs/massflow-interop.md) for measured memory/time and the safe operating envelope.
- **MS-Numpress-compressed mzML arrays** need the optional `pynumpress` package (`uv sync --extra numpress`); linear, PIC, SLOF, and their zlib-combined forms are supported. Without it, the reader reports `MissingDependencyError`.
- **Hardware control is out of scope for this repository, not just for v1.0.** Direct instrument control, actuation and the safety interlock layer that must precede them belong to a **different project**. MSMCP is a data and computation interface; the MCP application layer must never be the only barrier between a model and physical hardware. There is no instrument-control code here and none will be added.

See **[ARCHITECTURE.md](ARCHITECTURE.md)** for the full limitations list and the acceptance criteria (v1.0 and v1.1).

## Security notes

MSMCP is a **local, single-user server**: the MCP host spawns it as a child process with your credentials, so anything the server can do, a misused agent can do too. Keep these boundaries in mind:

To report a vulnerability, use GitHub's private vulnerability reporting for this repository — [SECURITY.md](SECURITY.md) has the scope and the process.

- **Trust boundary** — anyone who can drive the LLM client can drive the server. Run it only on machines you own; it speaks stdio by design and must never be exposed as a network service.
- **File access** — every file-reading tool (`load_mzml_summary`, `load_spectrum`, `generate_qc_summary`, and both `search_library`'s query and its `database_file` library path) is confined to a single allowed root directory (`src/msmcp/security.py`). The default root is the server's working directory, override it with `MSMCP_ALLOWED_ROOT`. Paths that resolve outside that root — including symlinks that point outside it — are rejected with `PathEscapeError`, and for imzML the paired `.ibd` payload is checked against the same root. Files are also capped by a size limit (`MSMCP_MAX_FILE_SIZE_BYTES`, default 500 MiB), a per-request spectrum-count limit (`MSMCP_MAX_SPECTRA`), and for imzML a pixel-ceiling (`MSMCP_MAX_IMZML_PIXELS`, default 262,144) checked before any spectrum is yielded; for compressed input — a `.gz` file or a zlib-compressed mzML binary array — the size limit is enforced against the **inflated** bytes as they are read (`bounded_stream` in `src/msmcp/security.py`), so a small compressed file cannot expand past the budget. Access failures are reported truthfully and distinctly (`InaccessiblePathError` for missing/unreadable paths, `MalformedFileError` for unparseable data, `UnsupportedFormatError` for vendor formats, `MissingDependencyError` when an optional decoder is absent) rather than as a generic failure.
- **Server-side data** — registered references are bounded (`MSMCP_MAX_REFERENCES`, `MSMCP_MAX_TOTAL_BYTES`), expire after `MSMCP_REFERENCE_TTL_SECONDS` (default 3600), are held read-only, and are namespaced. Exceeding a limit refuses the request; it never silently discards data a caller still holds. Reference identifiers are opaque random tokens, never object ids, addresses or paths.
- **Execution** — the executor limits active job coroutines (default 4). Running worker threads can outlive cancellation. A cancelled job's partial output is discarded rather than returned.
- **Checkpoint loading** — the LSM-MS2 adapter deserialises a checkpoint file (`torch.jit.load`, falling back to `torch.load` with `weights_only=True`); checkpoint files can execute arbitrary code, so only point `MSMCP_LSM_MS2_CKPT` at files you trust. A checkpoint that needs full-pickle loading is **rejected unless `MSMCP_LSM_MS2_ALLOW_UNSAFE=1` explicitly opts in** — that fallback (`torch.load` without `weights_only`) can execute arbitrary code from the file. The DreaMS adapter downloads pre-trained weights from the upstream repository on first use — pin the `dreams` install to a commit you trust.
- **Optional imaging dependency side effects** — importing the imaging `massflow` data manager reconfigures the Python root logger to write to stdout and creates a `logs/` directory in the working directory. MSMCP neutralises the first (it would corrupt the stdio framing) and documents the second. See [Supported input formats](#supported-input-formats).
- **No secrets** — the server stores no credentials, requires no API keys, and makes no network calls of its own. This is a design constraint, not a current limitation: MSMCP is intended for onsite, offline use, so remote database adapters are explicitly out of scope (see [ARCHITECTURE.md](ARCHITECTURE.md) → *Out of scope*).

## Configuration reference

| Variable | Default | Effect |
|---|---|---|
| `MSMCP_ALLOWED_ROOT` | process working directory | Filesystem root every file-reading tool is confined to |
| `MSMCP_MAX_FILE_SIZE_BYTES` | 500 MiB | Per-file size ceiling |
| `MSMCP_MAX_SPECTRA` | 1000 | Spectra a single request may process (`generate_qc_summary` caps here and states the cap in its report) |
| `MSMCP_MAX_IMZML_PIXELS` | 262144 | imzML pixel ceiling checked before any spectrum is yielded; override only after benchmarking the target hardware |
| `MSMCP_LIBRARY_VALIDATION_MODE` | `cached` | Library pre-dispatch validation mode: `cached` reuses content-bound receipts and falls back to the first-record probe on a miss; `strict` performs full pre-dispatch parsing and stores a receipt |
| `MSMCP_LIBRARY_VALIDATION_CACHE` | user cache directory | Local validation-receipt cache directory; no library contents are stored |
| `MSMCP_MAX_REFERENCES` | 128 | Live server-side data references |
| `MSMCP_MAX_TOTAL_BYTES` | 512 MiB | Summed payload size held by the reference store |
| `MSMCP_REFERENCE_TTL_SECONDS` | 3600 | Reference lifetime (`0` disables expiry) |
| `MSMCP_EMBEDDING_BACKEND` | `real` | `real` requires real inference; `mock` selects the test/dev-only stand-ins |
| `MSMCP_LIBRARY_FALLBACK` | `refuse` | `refuse` fails a search whose library is in an unsupported format; the exact value `synthetic` runs the labelled demonstration library instead. Any other value refuses |
| `MSMCP_DREAMS_CKPT` | unset | Path to a pre-provisioned local DreaMS embedding checkpoint for offline inference (otherwise the DreaMS backend downloads weights from upstream on first use) |
| `MSMCP_JOB_DB` | unset | Optional local SQLite path for durable job records; unset keeps the zero-infrastructure in-process executor. Interrupted jobs are reported failed, not resumed |
| `MSMCP_LSM_MS2_CKPT` | unset | Path to a bring-your-own LSM-MS2 checkpoint |
| `MSMCP_LSM_MS2_ALLOW_UNSAFE` | unset | `1` opts into full-pickle checkpoint loading (unsafe) |

`extract_chromatograms` has a separate per-call `max_spectra` ceiling of 10,000;
it does not change `MSMCP_MAX_SPECTRA` for other tools. The parameter counts
every source spectrum scanned, including other MS levels and scans outside an
RT filter. A call that would exceed it fails without returning a partial trace.
The existing allowed-root and 500 MiB file-size controls still apply.

See [Chromatogram extraction](docs/chromatograms.md) for its structured response
schema, calculation rules, limitations and MassPilot example.

Instrument-specific thresholds are deliberately **not** environment variables:
they are the per-call `instrument_class` argument described in
[Instrument classes](#instrument-classes), so the assumption behind a result
travels with the result rather than with the server's process environment.

---

*MIT License — Copyright (c) 2026 Eric Janusson.*
