# Developing MSMCP

This document holds the maintainer-facing detail — internals, testing, tooling
and layout — kept out of the [README](README.md) so the README can stay the
user- and agent-facing story (*what it does and how to use it*). For scope,
layer rules and the acceptance criteria, see
[ARCHITECTURE.md](ARCHITECTURE.md); for the plan of record, see
[docs/roadmap.md](docs/roadmap.md).

For agent workflows start with [AGENTS.md](AGENTS.md) and the
[task catalog](skills/CATALOG.md).

## Spectral foundation models

`src/msmcp/models/embeddings.py` defines a single adapter contract:

```python
class SpectralEmbedder(ABC):
    name: ClassVar[str]
    backend: ClassVar[str] = "mock"  # "mock" (test/dev-only) | "hf" (real inference)
    embedding_dim: int = 1024

    @staticmethod
    @abstractmethod
    def check_available() -> None: ...  # raises when the backend is unusable

    @abstractmethod
    def embed_spectrum(self, peaks, precursor_mz=None) -> np.ndarray: ...
```

- **Deterministic mocks (test/dev-only)** — `DreaMSEmbedder` and `LSMMS2Embedder` project peaks onto a fixed 1024-bin m/z grid, apply per-model intensity compression (√ for DreaMS, log1p for LSM-MS2), seed deterministic noise from the precursor m/z + peak content (order-independent BLAKE2b hash), and L2-normalise to `float32`. Identical spectra score exactly 1.0; shared peaks score proportionally; disjoint spectra score 0.0. **These are not learned models**: they exist only for hermetic tests/development, are reachable only under `MSMCP_EMBEDDING_BACKEND=mock`, and must never be reported as scientific results.
- **Real inference (DreaMS)** — `DreaMSInferenceEmbedder` (`src/msmcp/models/backends.py`) runs the official pre-trained 1024-d transformer (Bushuiev et al., *Nature Biotechnology* 2025). Install the package from source (`uv pip install "git+https://github.com/pluskal-lab/DreaMS.git"` — the `dreams` name on PyPI is an unrelated nanophotonics library) and the embedding checkpoint downloads automatically on first use. Spectra are embedded through the model's own preprocessing pipeline (DataFormat-A: peaks sorted by m/z, intensity max-normalised, fragments strictly below the precursor) via a temporary MGF file; the checkpoint load is cached per process and the output is L2-normalised float32.
- **Real inference (LSM-MS2)** — no public inference weights exist upstream (only peer-review code, `matterworksbio/LSM1-MS2`), so `LSMMS2InferenceEmbedder` is a bring-your-own-checkpoint adapter activated by the `MSMCP_LSM_MS2_CKPT` environment variable (the checkpoint must expose `encode(mz, intensity, precursor_mz)`); the embedding dimensionality is derived from the model output.
- **Backend selection** — `MSMCP_EMBEDDING_BACKEND=real|mock` (default `real`): `real` requires real inference and raises `EmbeddingBackendUnavailable` with install instructions when a model/checkpoint is unavailable; `mock` explicitly opts into the deterministic mocks for tests/development only. Legacy `auto`/`hf` values are treated as `real`. Tool reports disclose which backend produced each score (`real inference` vs `mock (dev/test-only, not a learned model)`).

**Scoring contract and failure boundary.** Classical scorers return a finite
value in `[0, 1]` under `msmcp.search.similarity.v1`. Embedding scorers
(`dreams`, `lsm-ms2`) return the raw signed cosine in `[-1, 1]` under
`msmcp.search.similarity.embedding.signed.v1` (owner decision, issue #103);
negative scores mean anti-correlation/divergence, not a mismatch verdict, and
are never clamped or rescaled. `_run_scan()` checks finiteness and the
method-specific range immediately after each score and before constructing
candidate rankings, provenance or reports; an invalid result raises
`MsmcpError` and fails the search rather than fabricating evidence. Embedding
cosine uses float64 normalization and stable equivalent arithmetic to avoid
float32 self-match overshoot and orthogonal-vector undershoot. The public
`EmbeddingScorer.score_many()` batch method shares that numerical calculation
but is not a library-search entry point. Reports and provenance name the
applicable contract. See `VALIDATION_SIGNED_EMBEDDING_103.md`: the real-DreaMS
MassBank measurement found 16.19 % negative pairs and rejected clamping and
non-negative rectification. These software checks are not scientific
validation.

**Library validation preflight.** Before dispatch, `search_library` runs
`msmcp.library_validation` in a worker thread (`asyncio.to_thread`) so full
strict parsing/content hashing do not block the event loop. The default
`MSMCP_LIBRARY_VALIDATION_MODE=cached` reuses content/parser-bound receipts and
falls back to the existing first-record probe on a miss;
`MSMCP_LIBRARY_VALIDATION_MODE=strict` fully parses all records before dispatch
and stores a receipt when `MSMCP_LIBRARY_VALIDATION_CACHE` is writable. Cache
write failures are logged and non-fatal. When a receipt was used, `_run_scan`
rechecks content identity after scanning and fails the job on endpoint
mutation. Preflight is not cancellable mid-parse; see
`docs/science/library-validation-receipts-2.md`.

## Asynchronous job orchestration

All long-running work goes through one interface, `JobExecutor` (`src/msmcp/execution/executor.py`):

```python
class JobExecutor(ABC):
    def submit(
        self, operation, fn, *, parameters=None, ttl_seconds=None
    ) -> JobHandle: ...
    def status(self, job_id) -> JobStatusSnapshot: ...
    def result(self, job_id) -> JobResult: ...
    def cancel(self, job_id) -> JobStatusSnapshot: ...
    def forget(self, job_id) -> bool: ...
    def list_jobs(self) -> tuple[JobStatusSnapshot, ...]: ...
    def shutdown(self) -> None: ...
```

v1.0 ships `LocalAsyncExecutor` as the default: CPU-bound work dispatched with `asyncio.to_thread`, bounded by a semaphore (`max_concurrency`, default 4), with a one-hour TTL on finished records. No external service or daemon is involved; setting `MSMCP_JOB_DB` optionally selects the local SQLite record store (`SqliteJobExecutor`).

- The dispatcher (`search_library`) resolves the real query peaks, then `submit`s the scan and returns a job ID immediately.
- The poller (`check_search_status`) reads the snapshot: `queued`/`running` → a wait message, `completed` → the full report **once** and a short digest on every later poll (`full_report=True` re-requests the report itself), `failed` → fixed recovery guidance or a generic internal error (the full diagnostic stays in the server log), `cancelled` → confirmation that partial work was discarded.
- A job the executor no longer knows about (a restart, or after its TTL) is reported as a **terminal failure**, never as an ambiguous pending state a client could spin on. By default that state is in-memory; setting `MSMCP_JOB_DB=/path/to/jobs.sqlite` selects `SqliteJobExecutor`, preserving settled reports/results across restart and reporting interrupted in-flight jobs as failed (not resumed).

**Statuses are MCP task statuses** (`working` / `completed` / `failed` / `cancelled`), and `JobStatusSnapshot.to_task_dict()` renders a snapshot into the shape of an MCP `Task`. The SDK the committed `uv.lock` resolves (`mcp` 2.3.0) exposes generic extension request registration and capability advertisement, but does not dispatch `tasks/*` or provide a Python Tasks-specific adapter. MSMCP exposes job semantics through its own polling tool and keeps the wire representation aligned with the MCP `Task` shape; the native Tasks adapter remains deferred (roadmap issue #7) pending installed-SDK support.

The repeatable readiness check is `validation/mcp_tasks_readiness.py` (guarded by
`tests/test_mcp_tasks_readiness.py`): it inspects the installed SDK's actual
request/result dispatch tables and checks for an official Python Tasks
extension/package, as well as exercising raw `tasks/*` requests over stdio.
Run:

```bash
uv run python validation/mcp_tasks_readiness.py
uv run pytest tests/test_mcp_tasks_readiness.py tests/test_server_contract.py -q
```

If the readiness check flips or its guard fails after an SDK upgrade, revisit
the Tasks adapter plan for #7 before upgrading the release. Passing confirms
current SDK dispatch lacks Tasks; it does not mean MSMCP has implemented them.

**Cancellation is honest about its limits:** a worker thread cannot be interrupted, so cancelling marks the job terminal and *discards* its output. A caller that sees `cancelled` never sees a partial result. A running cancelled job keeps its concurrency slot until its worker thread exits; `forget` and `shutdown` follow the same rule.

**Portability:** the executor is the seam. The default is in-process; an optional local SQLite durable record store is selected by `MSMCP_JOB_DB`; a process pool, job queue or Prefect can implement the same interface. Nothing in the core install depends on external infrastructure.

## Distribution checks

The `msmcp` package is published on
[PyPI](https://pypi.org/project/msmcp/#history), which is the authority for the
latest published version. The tree carries
`server.json` validated against the current MCP Registry schema, the PyPI
README ownership token, hermetic distribution tests, upgrade notes
([`docs/upgrading.md`](docs/upgrading.md)) and tested air-gapped wheelhouse
instructions. See [`docs/distribution.md`](docs/distribution.md) and
[`docs/registry-publication-1.2.1.md`](docs/registry-publication-1.2.1.md).

The root `Dockerfile` remains an optional local packaging starting point, not a
published artifact or registry entry; it uses `uv sync --frozen` against
`uv.lock` and launches the same stdio entry point as a source checkout. Build it
locally with:

```bash
docker build -t msmcp:local .
```

Container publication is deliberately not pursued now (the core wheel supports
offline installation and an OCI image adds maintenance, registry and host-mount
costs without a demonstrated need). Image signing and registry registration
remain explicit owner decisions; nothing is published or registered by the
default branch or CI.

## Developer ergonomics

- **Testing**: over 1,500 pytest cases across `tests/` (the `eval`-marked notebook test is deselected in the default `make test` run) — chemistry (exact masses against literature values, adduct validation), similarity (5.0-ppm boundary arithmetic, greedy matching, embedding semantics), **spectral scoring** (`test_scoring.py`: the `SpectrumScorer` contract and its invariants — unmatched intensity must lower the score, empty/zero-intensity spectra score 0.0 not `nan`, scorers are pure and thread-safe), embedding backends (backend resolution, hermetic real-inference pipelines with stubbed models, checkpoint-load safety gating, stdio transport protection), the **data-reference store** (`test_pointers.py`: registration, immutability, malformed/unknown/expired/wrong-kind failures, namespace isolation, byte and count ceilings, concurrent access from real threads), **provenance** (`test_provenance.py`: immutability, JSON-safety, digests, the multi-step chain), the **job executor** (`test_executor.py`: submit/status/result/cancel, non-blocking dispatch, concurrency cap, TTL sweep, traceback-carrying failures), **ingestion** (`test_mgf.py`, `test_ingest.py`: MGF parsing and its malformed inputs, format dispatch, MassFlow-backed imzML including the stdout-logging guard and a corrupt-payload path), search (a full dispatcher → executor → poller round trip, the once-then-digest delivery contract and its re-request, real vs. synthetic halves of the pipeline, scorer routing, cancellation, failure), the **spectral library reader** (`test_library.py`: real MSP, MGF, and SQLite libraries searched end to end, the security-boundary refusal, the pre-dispatch probe that makes a malformed library an immediate tool error, and an empty library that is read and reports no hits; `test_library_benchmark.py`: ground-truth per-perturbation recovery, including a perturbation that must fail to recover), the **spectrum index and ion mode** (`test_io.py`: the `list_spectra` index tool — MS-level and minimum-peak filters, the `max_spectra` truncation and the security-boundary refusal; plus the polarity each reader reports and the search report's polarity-mismatch flag, in `test_mzml.py`, `test_mgf.py` and `test_library.py`), the **exact isotope envelope** (`test_chem.py`: the multinomial M…M+n expansion, the previously-truncated halogen M+4 case, and the `isotopologues` bound), mzML parsing, QC, the security boundary, **chromatogram extraction** (`test_chromatograms.py`: scan-level TIC/BPC/XIC traces, retention-time filters, unit accessions, array lengths), **search significance safety** (`test_significance_safety.py`: verifies that production search cannot sample uncalibrated decoy nulls), **scientific validation** (`test_scientific_validation.py`: independent mzML writer, AME2020 masses, exact isotope expansions), the **wire contract** (`test_tool_schemas.py`), a **server-contract guard** (`test_server_contract.py`: server instructions agree with supported library formats, and the installed SDK exposes the generic extension request hooks that a future Tasks adapter would need — it does not implement MCP Tasks), an **end-to-end workflow** (`test_workflow.py`: load → reference → summarise → search → provenance → release, plus the assertion that a 100k-peak spectrum serialises to under 4 kB), an **interoperability contract probe** (`test_interop_probe.py`), an **end-to-end stdio smoke test** (`test_smoke_stdio.py`: initialize handshake, `tools/list`, a `tools/call`, and a check that every stdout line parses as JSON-RPC), and the **tie-aware correlation** the similarity validation reports (`test_spearman.py`). Tests run hermetically: embedding backends are pinned to the test/dev-only deterministic mocks and no network or external services are required.
- **End-to-end evaluation**: `notebooks/eval_msmcp.ipynb` is the benchmark/stress suite — precursor and adduct boundaries, embedding shape/determinism/degenerate-input cases, real mzML parsing and QC, the full async search state machine (including failure, cancellation, lost-job and concurrency-cap behaviour), the server-side reference flow, and a per-tool diagnostic table. `tests/test_eval_notebook.py::test_eval_notebook_passes_every_check` executes every code cell headlessly and fails if any recorded check fails or if a registered tool is never exercised; `make eval` runs it and prints the per-tool roll-up (a machine-readable copy lands in `notebooks/.eval_artifacts/eval_report.json`). It is marked `eval` and excluded from the default `pytest` run so `make test` stays fast — `make all` runs both. A structural guard (`test_notebook_is_structurally_valid`) runs with the normal suite and fails if the notebook stops parsing, compiles, or has stored outputs.
- **Scientific validation (opt-in)**: `validation/similarity_validation.py` compares MSMCP's `ClassicalScorer` against `matchms` `CosineGreedy` on a pinned MassBank release and measures held-out library recovery; `make validate-similarity` runs it, supplying `matchms` for that one command so neither the runtime nor `make test` depends on it (it skips cleanly when the dataset is absent). The claims, tolerances and per-capability status live in [`SCIENTIFIC_VALIDATION.md`](SCIENTIFIC_VALIDATION.md); the experiment and its stated limitations in [`VALIDATION_SIMILARITY.md`](VALIDATION_SIMILARITY.md). It is not part of the gate.
- **Where parameter documentation lives**: the MCP SDK builds each tool's `inputSchema` from the **function signature**, not from Pydantic models. Descriptions therefore belong on `Annotated[..., Field(description=...)]` in the signature; a description added only to an input model never reaches the host. The Pydantic models in each `tools/` module are for *validation* only (they are what raises `ValidationError` on bad arguments), and they deliberately carry no `description=`. `tests/test_tool_schemas.py` fails the build if a parameter reaches the wire undocumented, or if a body constraint (e.g. `ge=1, le=50`) is missing from the schema.
- **The server instructions are part of the wire contract too**: `msmcp.server`'s `instructions` string is the first thing a host reads, so it must agree with the tool descriptions. `tests/test_tool_schemas.py` asserts that it does — the drift that once told a model `search_library` was *always* synthetic is now a failing test.
- **Linting/typing**: `ruff` (E/F/I/UP/B/SIM/RUF), `mypy` and `basedpyright` all run clean over `src/`, `tests/` and the evaluation notebook, via `uv run ruff check .`, `uv run mypy` and `uv run basedpyright`. There are **no per-file suppressions for source code and no `ignore_errors` overrides**: the temporary debt from the earlier milestones has been removed rather than relocated. The only remaining ignore is `E402` on the notebook, where a cell must set environment flags before importing `msmcp`. The gitignored `drafts/` scratch directory is excluded from all three — it holds one-off scripts and audit probes, not shipped code; the audit *report* itself is kept in `docs/audit/`. The shipped `validation/` harness **is** type-checked (`mypy`'s `files` includes it) and must import cleanly without `matchms`, so the gate passes on a machine that never installs the optional validation dependency.
- **Formatting**: `ruff format`, line length 88, PEP 695 syntax, `from __future__ import annotations` throughout.
- **Design log**: [`docs/mcp-server-configuration.md`](docs/mcp-server-configuration.md) is a transcript of the early host-configuration sessions, unedited apart from local checkout paths replaced by `<REPO_ROOT>` — useful context for *why* the transport and logging boundaries are what they are, not a reference manual.
- **Audit**: [`docs/audit/2026-09-22-standard-audit.md`](docs/audit/2026-09-22-standard-audit.md) is a dated audit of the v1.0 tree, unedited apart from two local absolute paths replaced by `<REPO_ROOT>` for publication. The four critical findings it reports were repaired the same day (`eeeed69`, `44ac6b7`, `b77d5fe`), and its ordered backlog is where the open work items come from. It describes the tree it was written against, not the current one.

## Repository layout

```text
msmcp/
├── .github/workflows/ci.yml     # CI: the same gate `make lint`/`test`/`eval` run locally
├── pyproject.toml               # deps, dev extras, ruff/mypy/pytest config
├── uv.lock                      # reproducible lockfile
├── Makefile                     # developer pipeline: install/format/lint/test/eval/all (+ opt-in validate-similarity)
├── README.md                    # project overview: what it does, how to use it
├── DEVELOPING.md                # this file: internals, testing, tooling, layout
├── ARCHITECTURE.md              # scope, layers, limitations, acceptance criteria
├── CHANGELOG.md                 # what landed, by release
├── SCIENTIFIC_VALIDATION.md     # per-capability claim / evidence / status
├── VALIDATION_SIMILARITY.md     # the matchms/MassBank similarity experiment and its limits
├── docs/
│   ├── roadmap.md               # the maintained plan of record
│   ├── chromatograms.md         # scan-level chromatogram extraction specification
│   ├── sqlite_schema.md         # SQLite peak store schema and building guide
│   ├── interop-contract.md      # MassFlow–MSMCP interoperability contract (#49)
│   ├── mcp-server-configuration.md  # unedited design-session transcript (host setup)
│   └── audit/
│       └── 2026-09-22-standard-audit.md  # dated audit: findings and ordered backlog
├── examples/
│   ├── caffeine_library.msp     # synthetic worked-example MSP/NIST library (5 compounds)
│   ├── caffeine_spectrum.mgf    # synthetic worked-example MS2 query spectrum
│   ├── msmcp_infographic.html   # one-page visual overview (illustrative)
│   └── msmcp_interactive_application.html  # interactive mock-up (illustrative)
├── src/msmcp/
│   ├── server.py                # MCPServer transport layer + entry point
│   ├── errors.py                # shared error taxonomy (malformed/missing/inaccessible)
│   ├── security.py              # local file-access boundary (root, size, spectrum limits)
│   ├── provenance.py            # structured, immutable provenance records
│   ├── ingest.py                # format dispatch: file -> the right reader
│   ├── mzml.py                  # dependency-free mzML reader (MSMCP-owned)
│   ├── mgf.py                   # dependency-free MGF reader (MSMCP-owned)
│   ├── massflow_io.py           # MassFlow-backed imzML reader + stdout-logging guard
│   ├── library.py               # LibraryProvider + MSP, MGF, and SQLite library readers
│   ├── instruments.py           # instrument-class defaults for every experimental threshold
│   ├── state/
│   │   ├── pointers.py          # DataReference + PointerStore (bounded, TTL, namespaces)
│   │   └── store.py             # the process-wide store and tool-facing helpers
│   ├── execution/
│   │   └── executor.py          # JobExecutor interface + LocalAsyncExecutor
│   ├── models/
│   │   ├── embeddings.py        # SpectralEmbedder ABC + test/dev-only deterministic mocks
│   │   ├── scoring.py           # SpectrumScorer contract + classical/embedding scorers
│   │   ├── null_model.py        # fitted upper-tail null for offline research (#12, #72)
│   │   └── backends.py          # real-inference adapters (DreaMS/LSM-MS2) + resolver
│   └── tools/
│       ├── io.py                # ingestion, data references, compact summaries
│       ├── chem.py              # adduct shifts, isotope annotation
│       ├── chromatograms.py     # structured scan-level chromatograms (TIC/BPC/XIC)
│       ├── similarity.py        # ppm validation, classical + embedding cosine
│       ├── qc.py                # truthful QC metrics
│       ├── search.py            # executor-backed library scan
│       └── system.py            # server-level diagnostic tools (ping)
├── validation/
│   └── similarity_validation.py # opt-in: MSMCP vs matchms on a pinned MassBank release
├── notebooks/
│   ├── eval_msmcp.ipynb         # end-to-end evaluation/benchmark suite (see `make eval`)
│   └── .eval_artifacts/         # generated mzML fixtures + eval_report.json (gitignored)
└── tests/
    ├── conftest.py              # hermetic fixtures (mzML, MGF, imzML) + tool harness
    ├── test_chem.py
    ├── test_similarity.py
    ├── test_embeddings.py
    ├── test_scoring.py          # SpectrumScorer contract + its scientific invariants
    ├── test_search.py
    ├── test_security.py
    ├── test_mzml.py
    ├── test_mgf.py
    ├── test_ingest.py           # format dispatch + MassFlow imzML integration
    ├── test_instruments.py      # instrument-class defaults and their documented provenance
    ├── test_io.py               # list_spectra, the reference flow, and the scan budget
    ├── test_qc.py
    ├── test_pointers.py         # the data-reference store
    ├── test_provenance.py
    ├── test_executor.py         # the JobExecutor contract
    ├── test_library.py          # real library reader + the security boundary it crosses
    ├── test_library_benchmark.py # ground-truth per-perturbation recovery
    ├── test_null_model.py       # fitted upper-tail null, validated against sampled p-values
    ├── test_quickstart_example.py # the README's "Try it in 60 seconds", run as written
    ├── test_workflow.py         # end-to-end: load -> reference -> search -> provenance
    ├── test_tool_schemas.py     # wire contract: titles, annotations, param docs, constraint drift
    ├── test_server_contract.py  # server instructions + installed-SDK extension-hook readiness
    ├── test_zed_config.py       # .zed/settings.json and the README launch snippet agree
    ├── test_eval_notebook.py    # runs the eval notebook headlessly (`make eval`)
    ├── test_spearman.py         # tie-aware Spearman used by the similarity validation
    ├── test_validation_harness.py # validation harness protocol: split, leakage guard, skip/fail
    └── test_smoke_stdio.py      # end-to-end JSON-RPC session over a real stdio pipe
```

## Isolated worktrees

Risky or parallel work happens in a linked worktree, never in a checkout that
holds someone else's uncommitted changes. Each worktree is an independent
checkout with its own environment.

- Create one per task, based on the integration branch:

  ```
  git worktree add .worktrees/<name> -b <branch> origin/main
  ```

- **Sync its environment before running any tool.** Each worktree gets its own
  `.venv`; without this step `uv run pytest` (and ruff/mypy) can fall back to the
  active environment from another checkout and import the wrong `msmcp`:

  ```
  uv sync --extra dev --locked --offline
  ```

- Confirm the import resolves to this worktree, not another checkout:

  ```
  uv run python -c "import msmcp; print(msmcp.__file__)"
  ```

  It must print the worktree's own `src/msmcp/__init__.py`.

- **This is enforced, not just advised.** `tests/conftest.py` fails the whole
  run at import time if `msmcp`, `pytest`, or the running interpreter
  (`sys.prefix`) resolve outside this checkout's `.venv`. A test run that
  exercises one revision while importing another is a reproducibility hazard, so
  it is a hard error with an actionable message rather than a silent pass. The
  three must agree:

  ```
  uv run python -c "import msmcp, pytest, sys; print(msmcp.__file__); print(pytest.__file__); print(sys.prefix)"
  ```

  `sys.prefix` (not `sys.executable`) is checked: uv symlinks
  `.venv/bin/python` to its managed interpreter, so `sys.executable` can report
  the base path even when the venv is active.

- If the shell exports `VIRTUAL_ENV` from the primary checkout, `uv run` reports
  that it "does not match the project environment path" and ignores it — that is
  expected. `unset VIRTUAL_ENV` if a tool still resolves to the wrong checkout.

- Remove when done: `git worktree remove .worktrees/<name>`, then delete the
  branch. `.worktrees/` is gitignored.

These two commands are the whole procedure. A `make` target was considered and
deliberately not added: the real failure mode is environment resolution, not
worktree creation, so the sync step should stay visible rather than be hidden
behind a target.

## Gate and pushing

- Gate: `make lint` -> `make test` -> `make eval`, mirrored by
  `.github/workflows/ci.yml`. `make test` is the fast unit loop; `make eval`
  runs the notebook and writes fixtures and a report under
  `notebooks/.eval_artifacts/`. Preserve any required evidence before rerunning it.
  The [Makefile](Makefile) defines the commands. Each gate target depends on a locked
  development sync. Check an existing environment with `uv sync --extra dev --locked --check`.
  `make all` also formats files and packs the repository with Repomix. Avoid it for
  verification. See the [gate playbook](skills/quality-gate/SKILL.md) for details.
- `make validate-similarity` is the **opt-in** scientific validation (it needs
  an external MassBank dataset via `MSMCP_VALIDATION_DATA` and supplies `matchms`
  for that one command). It is deliberately **not** part of the gate, keeps both
  the runtime and the fast suite free of `matchms`, and skips cleanly when the
  dataset is absent. See `SCIENTIFIC_VALIDATION.md` and
  `VALIDATION_SIMILARITY.md`; a passing unit suite is not scientific validation.
- If `git push` fails with `could not read Username`, the credential helper is
  not wired up for a non-interactive shell. Supply it explicitly for that one
  command:

  ```
  git -c credential.helper= -c credential.helper='!gh auth git-credential' push origin <branch>
  ```
