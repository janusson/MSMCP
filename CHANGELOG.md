# Changelog

All notable changes to MSMCP are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.2.1] - 2026-12-31

### Fixed

- **Embedding cosine endpoint round-off.** Valid embedding self-matches (`+1`)
  and anti-parallel pairs (`-1`) could compute as `±1.0000000000000002` and be
  rejected by the signed-contract guard as `EXECUTION_FAILED`. The shared
  embedding cosine now uses the stable unit-vector identity at both endpoints,
  and score validation snaps only float64 round-off within `1e-12` of `-1` or
  `+1`. Non-finite and genuinely out-of-range scores still fail closed, and
  classical `[0, 1]` validation is unchanged.

### Release note

- `1.2.0` was prepared and tagged at `dc91e64` but its publication was withheld
  and is superseded by `1.2.1`; no `1.2.0` release exists on PyPI or GitHub.
  `1.2.1` includes the `1.2.0` candidate changes plus this endpoint correction.

### Documentation

- Added the `1.2.1` release qualification record, owner runbook, Registry
  publication and site handoff documents; preserved the `1.2.0` documents as
  historical withheld/superseded records. Documented the Dependabot limitation
  that a version `ignore` for `pynumpress` above the qualified `0.1.5` also
  filters security-update candidate versions while Dependabot alerts remain
  visible; a future qualified version requires manual configuration and fresh
  qualification.

## [1.2.0]

> **Not published.** The `1.2.0` tag at `dc91e64` omits the embedding cosine
> endpoint correction; publication was withheld and `1.2.1` supersedes it.

### Changed

- **Faster library metadata declaration resolution.** Library search now
  normalises repeated header keys through a bounded cache and groups each
  record's declarations in one pass instead of rescanning metadata per field.
  The source change (`perf/library-declaration-resolution` at `a85d926`)
  measured median search time on a fixed synthetic 10,000-spectrum MSP library
  falling from 0.741 s to 0.492 s (33.6% lower), with declaration semantics,
  eligibility counts, provenance and scores unchanged; regression tests cover
  the cache path and unchanged resolution behaviour.
- **Signed embedding similarity contract (owner decision, #103).** Embedding
  scoring methods (`dreams`, `lsm-ms2`) now report the raw signed cosine in
  `[-1, 1]` under `msmcp.search.similarity.embedding.signed.v1`; negative
  values mean anti-correlation/divergence, not a mismatch verdict, and are
  never clamped or rescaled. Classical similarity retains
  `msmcp.search.similarity.v1` in `[0, 1]`. `search_library` provenance names
  the applicable contract, and embedding reports state the signed range;
  non-finite or out-of-range scores fail closed. See
  `VALIDATION_SIGNED_EMBEDDING_103.md` and
  `docs/science/similarity-contracts-103.md`.

### Added

- **Content-bound library validation receipts with optional strict preflight
  (#2).** `MSMCP_LIBRARY_VALIDATION_MODE=cached` (default) reuses a
  content/parser-bound receipt matching the exact library bytes and falls back
  to the existing first-record probe on a miss; `strict` fully parses every
  record before dispatch and fails with a typed tool error on malformed data or
  SQLite sidecars. `MSMCP_LIBRARY_VALIDATION_CACHE` sets the local cache.
  Provenance adds `library_validation_mode` and `library_validation_status`
  (additive fields). Post-scan content recheck fails a job if the library
  changed after receipt lookup. See
  `docs/science/library-validation-receipts-2.md`.
- **Upgrade and deferred-adoption documentation.** Added
  `docs/upgrading.md`, `docs/release-1.2.0-candidate.md` and
  `docs/registry-publication-1.2.0.md`; preserved decision/finding records for
  #155/#10 (MassFlow reader parity, deferred upstream), #156/#59 (current
  matching policy retained), #158/#7/#9/#12/#17/#19 (research/upstream
  dispositions) and #152 (Analytical Data Exchange not adopted).

### Fixed

- Library pre-dispatch validation now runs in a worker thread so full strict
  parsing and content hashing do not block the event loop; validation receipt
  cache write failures (for example an unwritable cache path or read-only
  cache directory) are logged and never turn a successful validation into a
  dispatch failure.

### Documentation

- README rewritten around the product statement ("MSMCP connects mass
  spectrometry data to AI tools") with concise usage, tool and configuration
  references, while retaining the synthetic worked example and Zed launch
  snippet. Added the maintenance-only transition policy in `docs/roadmap.md`.

### Deferred

- Analytical Data Exchange (#152), MassFlow reader migration (#10/#155),
  matching-policy alternatives (#59/#156), calibrated significance/FDR
  (#12/#51/#17), MCP Tasks (#7), LSM-MS2 weights (#9) and OCI/registry
  publication (#19). No production scoring, threshold, identifier or existing
  serialized field was silently changed.

## [1.1.0]

### Fixed

- **Local library provider lifecycle, metadata, digest and policy boundaries
  (#2).** SQLite library providers now close connections deterministically on
  `describe()`, full iteration and early generator close. MGF library providers
  preserve all declared metadata headers (including `INCHIKEY`-style fields and
  formula) instead of dropping them, and `describe().n_spectra` counts spectra
  the parser will yield. Gzip inflation for library files now enforces the
  explicit `SecurityPolicy` size ceiling rather than a process default. Library
  digests cover the complete file within the validated policy ceiling instead
  of being suppressed above the general 64 MiB provenance cap. Search scoring
  and eligibility semantics are unchanged; the existing bounded first-record
  pre-dispatch probe and residual corruption-after-first-record limitation
  remain documented.

### Added

- **Optional durable local job execution and MCP Tasks readiness (#6, #7).**
  Setting `MSMCP_JOB_DB=/path/to/jobs.sqlite` opts into `SqliteJobExecutor`,
  which persists completed, failed and cancelled job records across process
  restarts until TTL under a single-writer database lock. The default remains
  the zero-infrastructure in-process `LocalAsyncExecutor`. Interrupted
  in-flight work is recorded as failed with an explicit not-resumed message
  and is never silently resumed. MCP Tasks remain deferred because installed
  `mcp` 2.3.0 excludes `tasks/*` from core dispatch and bundles no official
  Python Tasks receiver; `validation/mcp_tasks_readiness.py` records the
  repeatable SDK check, and MSMCP keeps `check_search_status`/`cancel_search`
  without inventing a competing protocol.
- **Scientific investigation and acceptance records integrated without policy
  changes.** Added the MassBank greedy-matching discrepancy measurement
  (`VALIDATION_MATCHING_59.md`, #59), the real DreaMS signed-score benchmark
  and owner-decision report (`VALIDATION_SIGNED_EMBEDDING_103.md`, #103), the
  held-out null-model negative validation (`VALIDATION_NULL_MODEL_12_51.md`,
  #12/#51), and the #2/#103/#9 acceptance assessment. These records preserve
  the production fail-closed score contract, uncalibrated ranking and disabled
  significance/FDR behaviour; they are evidence for separate owner decisions,
  not changes to scoring or statistical inference.
- **Release handoff reconciliation (#19).** Recorded verified 1.0.4 tag, PyPI,
  GitHub Release, artifact digest, offline install and registry manifest facts,
  preserved the OCI publication deferral, and documented the remaining owner
  interactive MCP Registry publication action in
  `docs/deployment-handoff-issue19.md`.

### Security

- **Structured MCP error contract and input hardening.** Every failed tool call
  now returns `isError: true` with a stable `structuredContent.error` payload
  (`code`, `category`, sanitized `field_paths`, input-free `message`,
  `recovery`). Invalid adducts/formulas/peaks, unsupported formats, malformed
  files, reference/job errors and missing dependencies no longer masquerade as
  successful text results or leak raw caller values, filesystem paths or
  exception text. Unknown arguments are rejected against
  `additionalProperties: false`; schemas advertise peak tuple cardinality and
  physical bounds (finite positive m/z, finite non-negative intensity, 100k
  inline peaks per side), adduct syntax, job IDs and reference identifiers.
  Scientific negatives and insufficient-evidence statuses remain successful
  results. Tool annotations now reflect reference allocation, background job
  creation, report consumption, destructive release/cancel and optional-network
  model tools. See `docs/protocol-error-contract.md`.
- **Path-boundary classification and hardened container runtime.** Ingestion
  enforces the allowed-root check before format classification so out-of-root
  inputs are always reported as boundary violations. The `Dockerfile` now runs
  as non-root UID/GID `10001:10001`, makes `/app` non-writable, executes the
  installed entry point directly with `UV_NO_SYNC=1`/`UV_NO_CACHE=1`, and is
  qualified under read-only root, `--network none`, `--cap-drop ALL` and
  `no-new-privileges` by `validation/container_qualification.py` (hosted CI
  `container` job).
- **Optional ML network disclosure and offline checkpoints.** `compute_cosine`
  and `search_library` now declare `openWorldHint: true` and describe DreaMS
  weight downloads; `MSMCP_DREAMS_CKPT` supports pre-provisioned local DreaMS
  checkpoints for offline inference, and missing/unreadable checkpoints for both
  DreaMS and LSM-MS2 produce actionable errors. The core analytical path remains
  offline.
- **Package licence metadata.** `pyproject.toml` now declares `license = "MIT"`
  and `license-files = ["LICENSE"]`; the README ownership token and registry
  manifest remain valid and packaged.

### Added

- **Bounded acquisition-aware QC evidence (#17).** `generate_qc_summary`
  reports representation-aware noise-floor applicability (no numeric noise
  floor or `k·MAD` cutoff is estimated), centroided fragment-region
  observations for an unambiguous precursor, observed prior-MS1 isolation-window
  composition with explicit association/timing/transmission limits, and
  source-declared isolation purity/transmission terms. Missing, ambiguous and
  conflicting inputs remain explicit statuses; existing sections and tool
  inputs are unchanged.
- **Deterministic background, diagnostic-coincidence and isolation-interference
  primitives (#17).** Added transport-independent estimator primitives that
  require explicitly declared background samples, refuse thresholds for
  centroid/undeclared-profile origins or insufficient/censored/saturated/zero
  scale evidence, report per-coincidence mass error/intensity/applicability/
  acquisition context with optional background model, and report observed
  other-peak isolation-window occupancy without implying transmitted-ion
  purity. Added a deterministic synthetic and real-fixture validation receipt
  with dataset SHA-256 digests. QC now includes bounded diagnostic match detail
  and observed other-window metrics; no scoring, confidence, SNR or FDR
  semantics changed.
- **Independent real-fixture validation for acquisition context (#16).** Added
  five pinned OpenMS mzML fixtures covering referenceable parameter groups,
  configuration/scan overrides, unlinked scan settings, multiple scans and
  precursors, external spectrum identifiers, per-spectrum source/processing
  references and unitless/generic activation declarations. Added an independent
  ElementTree oracle script and receipt (`validation/issue16-acquisition-fidelity.json`)
  plus real-fixture tests. Preserved spectrum-level `sourceFileRef` and
  `dataProcessingRef` identifiers on `InstrumentContext` as additive fields.
  Documented the issue #16 acceptance reconciliation and optional extensions.
- **Calibration, retention-time alignment and analytical comparability
  primitives and bounded MCP interface (#18).** Added pure deterministic
  `msmcp.comparability` functions for signed mass residuals, explicit anchor
  matching, OLS/Huber offset/affine calibration with sufficient independent
  anchors and conditioning checks, constant/affine/monotone piecewise-linear RT
  alignment with coverage/extrapolation refusal, separate held-out validation
  with an overfitting/degradation diagnostic, and separate mass/RT/context
  comparability reports using observed residual intervals and explicit
  assumptions. Added read-only `assess_acquisition_comparability` returning
  schema-versioned structured evidence with no composite score, silent
  recalibration or source mutation. Added deterministic synthetic and
  real-fixture validation receipt
  (`validation/issue18-comparability-validation.json`) and interoperability
  assessment for MassFlow/MassPilot.
- **MassFlow data-access qualification for issues #10 and #3.** Re-ran the
  separate-environment interoperability probe against analytical MassFlow main
  `cd1bbc8` (published imaging library `massflow 0.1.4` remains distinct) and
  documented that mzML/MGF readers are not equivalent yet (MS1, acquisition
  context, RT normalisation and error boundaries differ), so MSMCP keeps its
  own readers with provenance naming the actual backend. Added a reproducible
  synthetic imzML ingestion benchmark with memory, timing, provenance and
  boundary failure results, plus an enforced configurable
  `MSMCP_MAX_IMZML_PIXELS` / `SecurityPolicy.max_imzml_pixels` ceiling
  (default 262,144) checked before any spectrum is yielded. Added a precise
  upstream engineering handoff and safe operating envelope.

## [1.0.4]

### Added

- **MCP Registry manifest and offline distribution guide.** Added `server.json`
  for the `io.github.janusson/msmcp` PyPI package, the PyPI README ownership token
  required by the official registry, hermetic manifest/packaging checks, and
  tested air-gapped wheelhouse installation instructions. Documented the decision
  not to publish an OCI image and the verified publication infrastructure.

## [1.0.3]

### Fixed

- **Documentation reconciled with qualified behaviour.** Corrected
  library-format/Numpress coverage, executor cancellation and recovery guidance,
  source-digest limits, distribution status, query-validation descriptions,
  agent-workflow instructions and significance/ranking references. Historical
  1.0.2 qualification records remain labelled as historical evidence.
- **Library search retains only the displayed top 20 candidate records.** The
  scan still counts every ranked candidate, reports and summarises the full
  total, and records `n_hits` in provenance; discarded candidates, peak arrays
  and metadata are not retained. Search ordering remains score-descending with
  first-seen tie stability.
- MCP tools return actionable recovery guidance for expected input failures
  while keeping internal diagnostics in server logs. Missing optional
  dependencies now distinguish the imaging extra for imzML from the numpress
  extra pinned to pynumpress==0.1.5 for MS-Numpress arrays.
- MGF library records retain source NAME and TITLE metadata. The display label
  uses NAME, then TITLE, then the record index.
- Wheel and source distributions include the PEP 561 type marker.

### Security

- **File-derived text is escaped before it reaches a report.** Compound names,
  formulas, source paths and digests from caller-supplied mzML/MGF/MSP files now
  pass through `msmcp.reporting` (`escape_inline`, `escape_table_cell`,
  `fenced_code`) instead of being interpolated raw. Escaping protects Markdown structure.
  The untrusted-data note marks file content for the host.
  `load_spectrum`'s out-of-range refusal, provenance blocks, and report summaries
  in `io` now consistently escape paths and digests.
  Screen-style reports also carry `UNTRUSTED_DATA_NOTE`. See
  `skills/untrusted-report-text/`. The rendering rule is now part of
  `AGENTS.md`. `release_reference` also escapes the caller-supplied reference
  it echoes, including in its idempotent not-held reply.
- **File-usage refusals escape the path they quote.** `search_library`'s
  out-of-range and empty-query messages and `generate_qc_summary`'s
  no-spectra message now pass the caller-supplied path through
  `escape_inline`, so a file name containing `&`, `>` or a backtick cannot
  reshape those messages - or close the code span they sit in - before an LLM
  host reads them.
- **Malformed input can no longer surface as an internal fault.** A non-UTF-8
  MGF/MSP and a truncated or CRC-corrupt `.gz` mzML/MGF now raise
  `MalformedFileError` instead of leaking `UnicodeDecodeError`, `EOFError` or
  `gzip.BadGzipFile` out of the parsers. Found by the new Hypothesis suite
  (`tests/test_parser_robustness.py`); `security.open_text_stream` and
  `security.malformed_stream_errors` are the shared fix.
- **Failed search jobs use fixed recovery guidance or a generic internal
  error.** The full diagnostic goes to the server log.
- **DreaMS is pinned to a commit.** The optional embedding backend installs
  from source; the URL now carries `DREAMS_COMMIT`
  (`dbec3a0b514a99e5056cfccde4559fda8cfe8129`) rather than a moving default
  branch. `make install` syncs with `--locked`, and `.github/dependabot.yml`
  plus an optional `detect-secrets` pre-commit hook close the supply-chain and
  secret-scanning loops. `pip-audit` reports no advisories against the locked
  set. Details in `SECURITY-REVIEW.md`.

### Added

- **PEP 561 marker `py.typed` published in package distribution.** Added
  `src/msmcp/py.typed` so downstream static type checkers (such as `mypy` and
  `basedpyright`) recognize `msmcp` as a typed package and analyze its types
  without requiring custom stubs or raising `import-untyped` errors.
- **A reproducible workflow example, installation to interpretation.**
  `examples/workflow/` downloads the pinned MassBank `2026.03` release, verifies
  its SHA-256 before reading it, and derives a small deterministic subset with a
  held-out measurement of a compound whose other measurements stay in the
  library. `run_workflow.py` drives an installed server over stdio through QC, a
  spectrum reference, a context-gated search and polling, and `INTERPRETATION.md`
  explains what the resulting report does and does not license. The dataset is
  never committed; the derived files are gitignored.

### Changed

- **A library record the scorer cannot use is refused where it is read, not
  inside the search job.** Every reader accepted a peak whose value merely
  *parsed*: `110.0713 nan` became a peak, the library probe passed, the search
  was dispatched, and the scan then died with
  `ValueError: reference peak [0] has non-finite intensity (nan)` — an internal
  fault naming neither the library nor the record. Library peaks now cross the
  same domain the scorers require (finite positive m/z, finite non-negative
  intensity) at the reader, so MSP reports the line, MGF the library spectrum
  index and SQLite the spectrum id, and a bad first record refuses the call
  before dispatch like every other malformed library. Acquisition ingestion is
  unchanged: it still preserves what the file declares, because QC reports
  non-finite and negative intensities instead of presenting a cleaned-up file.

- **An unreadable library path is refused, not answered from a fabricated
  library.** `search_library` substituted a deterministic synthetic library
  whenever no reader understood `database_file`. The banner disclosed it, but a
  fabricated hit table is still a fabricated hit table, and a real library in an
  unsupported format is the likeliest way to meet one. The synthetic library is
  now demonstration-only: set `MSMCP_LIBRARY_FALLBACK=synthetic` (default
  `refuse`), the same rule as `MSMCP_EMBEDDING_BACKEND=mock`. The value is
  matched exactly, so `Synthetic`, a padded value or any other near-miss
  refuses, and the refusal says the flag was set but not honoured. The refusal is a
  deliberate tool error naming the supported formats and the flag, so the caller
  reads the fix instead of a generic execution failure. When the demonstration
  library is used, the report banner and the provenance both record it.
  **Behaviour change:** a path in an unsupported format that previously returned
  a report now fails.
- **The workflow example documents where it reads and writes.**
  `examples/workflow/README.md` now lists `--data`, `--out` and `--server`,
  separates the gitignored in-checkout defaults from data prepared elsewhere,
  and states what a successful run prints so a reader can tell a working
  checkout from a broken one. `run_workflow.py` creates the report's parent
  directory and carries help text for both paths.
- **Seed the placeholder library from the file name, not the checkout path.**
  `_library_spec` now derives its `(n_spectra, seed)` from
  `Path(database_file).name`. The synthetic fallback never opens the file, so
  the directories above it carried no meaning; seeding from the absolute path
  meant one commit generated a different placeholder library in every
  checkout, and the evaluation notebook consequently exercised a different
  report branch per machine. The placeholder contents for a given fixture name
  change once as a result. No reader, scorer, tolerance, threshold, or report
  wording changes, and no library that is actually read from disk is affected.

### Testing

- **Fast-suite guards for two contracts that only the slow lane covered.**
  `tests/test_tool_schemas.py` now pins the no-hit line a host receives (it was
  checked only by `make eval`, which accepted either results block), and
  `tests/test_server_stdio.py` launches the real stdio server and asserts the
  advertised tool surface, the reported version against the installed
  distribution, and a clean shutdown on stdin EOF. `tests/test_search.py` pins
  the placeholder-library seed against the checkout path.
- **`compute_cosine` and library search are pinned to the same score.** The
  greedy matcher exists twice — `msmcp.tools.similarity._match_peaks` for the
  tool, `msmcp.models.scoring.ClassicalScorer` for a library scan — and nothing
  compared them, so a change to either tie-break, window edge or normalisation
  could have made the same pair of spectra score differently in the two tools.
  `tests/test_scorer_parity.py` now asserts one score for randomised, tie-heavy,
  all-zero and window-edge inputs at four tolerances. It fails if either the
  inclusive window edge or the all-peaks normalisation drifts.

### Fixed

- **`load_spectrum` no longer returns a spectrum with a null source digest.**
  The tool captured provenance with the shared 64 MiB digest default even
  though its input policy admits files up to `MSMCP_MAX_FILE_SIZE_BYTES`
  (500 MiB by default), so any readable source between those bounds was
  returned with `digest: null`. The content digest now uses the same explicit
  file-size budget as `extract_chromatograms`, the source identity is checked
  before parsing and after hashing, and a source whose complete SHA-256 cannot
  be established is refused instead of returned unverifiable. The digest binds
  exact bytes, not who produced the file. Documentation and error text now say
  "content digest" rather than "authentication".
- **A conforming mzML with an extra per-peak array is read, not refused.**
  The reader required every `binaryDataArray` to be *either* m/z or intensity
  and raised `MalformedFileError` otherwise, but that also fires for an array
  claiming *neither* — which mzML permits and producers routinely emit: ion
  mobility (`MS:1002816` mean / `MS:1003154` deconvoluted, standard in
  timsTOF, DTIMS and FAIMS exports), charge (`MS:1000516`) and
  signal-to-noise (`MS:1000517`).
  Such a file was reported as corrupt and every mzML-reading tool —
  `load_mzml_summary`, `list_spectra`, `load_spectrum`, `generate_qc_summary`,
  `extract_chromatograms` and `search_library`'s file query — was blocked by
  it. Unscored per-peak arrays are now skipped, while an array that claims
  *both* roles is still refused and a spectrum with no m/z or intensity array
  still raises. This is compatibility with such files only. A skipped array is
  not decoded, length- or encoding-checked, interpreted, scored or reported, so
  analyses that depend on its values are not supported. Skipping is not
  scientifically neutral in general: it is appropriate only when the retained
  peaks do not depend on the skipped array. Compatibility with native
  ion-mobility acquisitions is not verified, and this entry does not add
  ion-mobility, charge or signal-to-noise analysis.
- **Say why the precursor gate did not run.** The search report printed "the
  query does not state a usable MS2 precursor m/z" whenever no candidate was
  precursor-checked — including when the query *did* state one and the library
  stated none. It now separates a gate that was not applied (no usable query
  precursor) from one that could not be evaluated (no reference states a
  precursor, with the count), so a reader is not pointed at the wrong side of
  the comparison. New tests pin all four states and the trap where a library
  written with `PEPMASS` instead of `PrecursorMZ` silently loses every
  precursor while the search still returns hits.
- **A non-physical query precursor is no longer used as a context gate.** A
  query spectrum declaring `PEPMASS=0` crashed the scan with
  `ZeroDivisionError`, and a declared `nan`/`inf` precursor excluded every
  library candidate, so the report read as "no candidate matches this
  precursor". A declared precursor is now usable only when it is finite and
  positive; otherwise the gate is not applied, the ranking is reported as
  fragment-only exploratory, and every candidate stays ranked as *unknown*.
  New tests pin the rule on `QueryContext`, on the eligibility decision, and
  end to end from an MGF file.
- **MSP metadata selection is deterministic, and record boundaries are read
  correctly for header aliases.** The MSP reader chose between duplicate
  spellings of a field (`Name:`/`Compound:`, `Formula:`/`MF:`/`MolFormula:`,
  `PrecursorMZ:`/`PMZ:`, `Ionmode:`/`IonizationMode:`/`Polarity:`) by iterating
  a `frozenset`, whose order depends on `PYTHONHASHSEED`, so one file could
  yield different names or ion modes between server runs. The selection now
  follows a fixed, documented order. A second name-class line inside one
  record's header (`Name:` then `Compound:`, or the reverse) no longer starts a
  new spectrum, so the first declaration is not discarded and record indices
  are correct. A header key repeated within one record keeps its later value,
  as before, and the repetition is counted as `repeated_declarations` in the
  library description and in the search provenance when it occurs. Where the
  spellings of a name disagree, the display name follows the fixed precedence and
  every spelling is kept in the record's metadata. Contradictory scientific
  declarations are handled by the next entry.
- **Contradictory library declarations no longer select a value for gates.**
  When a record's polarity, precursor m/z, formula, charge or adduct is declared
  more than once with different values, the reader now reports the field as
  *ambiguous* and supplies no scalar value for it, instead of taking the first
  spelling in a fixed order. Equivalent declarations (for example `P` and
  `positive`, `2+` and `+2`, `C8H10N4O2` and `C8 H10 N4 O2`, or precursor values
  that are numerically equal) still resolve to one value. A declaration that
  cannot be interpreted is reported as *invalid*, which also supplies no value:
  formulas with isotope labels or unknown symbols, zero element counts, and
  non-finite or non-positive precursor m/z. Eligibility labels an ambiguous or
  invalid candidate as *unknown*, with a reason that names the field, so it is
  neither matched nor excluded on that field. The search policy identifier moves
  from `ms2_precursor_polarity_charge_adduct.v1` to `.v2` because candidates
  that a fixed precedence used to exclude on a silently chosen value are now
  unknown. Results generated under `.v1` are not reinterpreted. Every declaration
  stays in metadata, and the report and provenance state when contradictions were
  found.
- **A declared scalar must be a usable value, or the file is malformed.**
  `msmcp.mgf` reported `RTINSECONDS=1e309` as `retention_time=inf` and
  `PEPMASS=inf`/`0`/`nan` as a precursor, while `msmcp.mzml` already refused a
  non-finite `scan start time`. Both readers now apply one rule at the
  boundary: a *declared* retention time must be finite, and a *declared*
  selected-ion m/z must be finite and greater than zero. Anything else raises
  `MalformedFileError` naming the field (and, for mzML, the spectrum) instead
  of being reported as `None` — which would hide the corrupt value — or as
  `inf`/`nan`, which would present it as a measurement to `list_spectra`, QC and
  the search's precursor gate. An *absent* field still yields `None`, so no
  value is invented. The optional MassFlow/imzML reader is unchanged: its
  scalars come from the backend, not from mzML cvParams.


## [1.0.2] - 2026-11-09

### Dependency isolation

- Move the lowercase imaging `massflow` distribution out of core dependencies
  into `msmcp[imaging]` (`uv sync --extra imaging`). It is unrelated to the
  analytical MassFlow engine despite sharing its distribution name; keep those
  installations separate. Core mzML/MGF APIs and ingestion semantics are unchanged.
- Keep imzML loading lazy and report missing/incompatible imaging imports with
  source-install guidance. Preserve `ping`'s public fields and clarify that they
  inventory distribution metadata, not backend compatibility; optional absence
  is healthy. Real imaging integration tests skip in core-only environments.

### Fixed

- **Accept either results block in the evaluation notebook's report check.** The
  significance-withdrawal change replaced the search report's no-hit line, but
  the notebook still required the removed `No hits passed the significance
  threshold` sentence, so `make eval` only passed where the path-derived
  synthetic library happened to rank candidates. The check now reads the
  results-block marker the payload actually carries (the ranked hit table, or
  the `No context-eligible or context-unknown library candidates.` line), so a
  checkout whose placeholder library is excluded by the context gate passes
  too. Wording of the check is held in one place per notebook rather than
  duplicated.
- **Validate complete formula strings.** Formula parsing now rejects skipped or
  trailing characters and non-positive atom counts while continuing to
  accumulate legitimately repeated elements.
- **Use one signed-charge electron convention for every adduct.** Shifts are
  derived from neutral-atom composition minus net charge times electron mass;
  multiply charged proton adducts no longer subtract electrons twice, and the
  sodium/hydrogen exchange adducts use the same charge bookkeeping. Expected
  values are pinned to test-local independent neutral-mass references.
- **Fail closed for SMILES without RDKit.** Removed the static/mock converter
  and formula-string passthrough. Explicit formula input still works without the
  optional `chem` extra; SMILES requires RDKit and rejected input returns an
  error rather than a plausible but incorrect formula.
- **Bound isotope calculation work and stabilize rare-isotope normalization.**
  Formula/SMILES inputs are limited to 4,096 characters and 10,000 total atoms;
  relative isotope probabilities are normalized to the monoisotopic abundance,
  avoiding underflow for formulas such as selenium-rich compositions.
- **Require positive m/z in cosine scoring.** Non-positive mass coordinates were
  previously accepted and could produce a perfect similarity for physically
  invalid peak lists. Scorers now reject them; raw ingestion remains unchanged.
- **Exclude ignored local artifacts from source distributions.** A reproduced
  build included an ignored `.cache` directory in the sdist. Explicit exclusions
  now keep local caches, worktrees, environments, build output and credentials
  out of release archives.
- **Raise the minimum MCP SDK to patched 2.2.0.** The candidate lock already
  resolves MCP 2.3.0; the published requirement now excludes the advisory's
  vulnerable `<2.2.0` range. Exact 2.2.0 compatibility passed the installed
  stdio-client qualification.
- **Bound decompressed reads before materialization.** `read`, `read1`, and
  `readinto` now cap each underlying request at the remaining byte budget plus a
  one-byte overflow sentinel, so gzip readers refuse expansion before an
  unbounded buffer is returned to the wrapper.

- **MGF libraries now report the ion mode the MGF reader parsed.** `MGFLibraryProvider`
  built its `LibrarySpectrum` objects without the `polarity` field, so an MGF
  library's `IONMODE` was read but dropped before the search could flag a
  polarity mismatch. The provider now carries it through, and
  `tests/test_library.py` pins it.

- **`list_spectra` reports which ceiling stopped the scan.** The listing is
  bounded by both the caller's `max_spectra` (rows) and the security policy's
  per-request spectrum budget (`MSMCP_MAX_SPECTRA`, spectra read); the footer now
  names whichever stopped it, so a truncated index is never presented as a
  complete one. Previously the scan could read the whole file to satisfy a
  filter that matched few rows.

- **The worked-example caffeine spectrum no longer contains a physically
  impossible fragment.** The synthetic query and library entry carried an
  m/z 500.1 product ion for a singly protonated 195.09 precursor, which cannot
  arise by fragmentation. The peak is removed, the files and README are labelled
  as fabricated demonstration data rather than measured spectra, and
  `tests/test_quickstart_example.py` still drives the flow end to end.

- **The byte budget now bounds what a compressed input inflates to, not only
  what it occupies on disk.** `MSMCP_MAX_FILE_SIZE_BYTES` was checked with a
  `stat` against the bytes on disk, but every reader inflates `.gz` inputs
  transparently — and a plain `.mzML` carries zlib-compressed binary arrays that
  inflate inside the parser — so a small file inside the allowed root could still
  make the server materialise an arbitrarily large blob, breaking the module's
  stated guarantee that a path inside the root cannot cause an unbounded read.
  The decompressed streams are now bounded so the ceiling applies to the bytes
  actually produced (`security.bounded_stream` for `.mzML.gz`, `.mgf.gz` and
  `.msp.gz`, and a bounded zlib inflate for mzML binary arrays), and a
  decompression bomb raises `FileSizeExceededError` instead of being read.
  Refusing the bomb and still reading a legitimate compressed input are both
  tested.

- **The server no longer tells the model that `search_library` cannot read a
  library from disk.** The `initialize` instructions still carried the
  pre-reader caveat — "still scans a synthetic in-memory library rather than the
  library file you name" — so a host that trusted its server description never
  passed an `.msp` path, and the supported-format list named only acquisition
  formats. The instructions now state that an MSP/NIST-style text library is
  read from disk through the same security boundary as an acquisition, that any
  other path is a labelled synthetic fallback, and that hits are candidate
  matches rather than identifications. A test now asserts the instructions name
  every library suffix `search_library` accepts.

- **A metadata-only MSP record no longer makes an entire library
  unsearchable.** A record with header lines but no peaks raised, so
  `GNPS-LIBRARY.msp` died 1,242 records into 15,749, and two other public
  libraries the same way (68 such records in that library alone). They are now
  skipped and counted, and the count reaches `LibraryInfo` and the search
  provenance, because a reader that drops records silently is no better than one
  that fails. The `Num Peaks` mismatch check is unchanged.

- **`search_library` no longer silently searches spectrum 0.** On a real
  LC-MS/MS file that is an MS1 survey scan — a meaningless query against an MS2
  library. `spectrum_index` selects the spectrum, the dispatch reply names what
  it will search (index, MS level, retention time, precursor m/z, peak count),
  and a spectrum with no peaks is refused before a job is dispatched.

- **mzML spectra with a legitimately empty payload are read.** A zero-length
  `binaryDataArray` is legal mzML meaning the spectrum has no peaks, written
  either as a self-closing `<binary/>` or by omitting `<binary>` entirely.
  `COE001_16ppm_5uL.mzML` (Bruker maXis QTOF) carries 4,990 empty arrays across
  2,495 of its 9,286 spectra, and the reader aborted on the third spectrum,
  losing the 6,791 that follow. Emptiness and corruption are told apart by the
  spectrum's declared `defaultArrayLength`, so an empty payload in a spectrum
  that declares peaks is still a `MalformedFileError`.

### Changed

- **Gate library candidates on query acquisition context (#79).** Search now
  carries the query's MS level, precursor m/z, polarity, charge and isolation
  window into the request and report. An MS1 or non-MS2 query is refused rather
  than scored as MS/MS evidence. For an MS2 query with a stated precursor, the
  declared instrument-class precursor tolerance is applied before ranking, and
  records whose stated polarity, charge or adduct conflicts are excluded.
  Records that omit context remain ranked but are labelled *unknown*; a direct
  peak-list query is reported as fragment-only exploratory. Reports and
  provenance record eligibility counts, exclusion reasons, and only the
  tolerance actually applied. These are software-contract checks, not an
  identification-accuracy or FDR validation.
- **Apply the per-request spectrum budget to indexed reads.** `load_spectrum`
  and file-based `search_library` now reject indices that would require scanning
  beyond `MSMCP_MAX_SPECTRA`, before opening/iterating the source. The MCP schema
  advertises the configured maximum rather than allowing an impossible request.
- **Bound full-acquisition QC scans.** `generate_qc_summary` now stops at
  `MSMCP_MAX_SPECTRA` without recounting the full source. When the ceiling is
  reached, the report says complete acquisition coverage is unconfirmed and
  labels TIC as applying only to the analysed spectra.
- **Parse stated precursor charge and isolation window.** The mzML reader
  carries `MS:1000041` charge state and the isolation-window offsets when the
  file states them; MGF carries `CHARGE`. Missing values stay `None` and are
  never inferred.
- **Reject spectra outside cosine's numeric domain.** Classical and embedding
  scorers now reject non-finite or non-positive m/z values and non-finite or
  negative intensities;
  `compute_cosine` validates inline inputs, and `search_library` rejects an
  invalid real query before dispatch. Raw file ingestion is unchanged: signed
  baseline-corrected data is not clipped and cannot be passed to these cosine
  scorers without an explicit upstream transform.
- **Bound isotope calculation inputs and avoid monoisotopic-probability underflow.**
  Formulae are limited to 10,000 total atoms and identifiers to 4,096 characters;
  isotope convolution now works with probabilities relative to each element's
  monoisotopic abundance. This prevents zero-denominator failures for formulas
  with rare monoisotopic isotopes and bounds CPU work for this small-molecule tool.
- **Withdraw unvalidated search significance claims.** `search_library` now
  returns similarity-ranked candidates for every library size, with no decoy
  sampling, p/q-value output, or significance filtering. Reports, repeat-poll
  digests and provenance disclose the uncalibrated status. The summary now uses
  null significance/threshold fields and `n_hits` counts ranked candidates;
  clients relying on the old p/q columns must adapt. Decoy utilities remain for
  offline research only. See `VALIDATION_SIGNIFICANCE.md` and the updated
  `SCIENTIFIC_VALIDATION.md` for the evidence and restoration criteria.

- **The search null is fitted, not sampled (roadmap `#12`).** `search_library`
  drew 40 decoy scores per library spectrum, so the statistical cost was linear
  in the library and the empirical p-value floor `1/(n_null + 1)` capped the
  smallest expressible q at ≈0.025 — a large library could not report a strong
  match however good it was. A **fixed** decoy sample is now drawn
  (`NULL_SAMPLE_SIZE`, independent of the library) and the upper tail is fitted
  with a generalised Pareto distribution by the method of moments
  (`msmcp.models.null_model`); significance above the threshold is read from the
  fitted survival function, so a q-value below the sampled floor is expressible
  and the *null* cost is constant. The report names the model, its threshold,
  shape and scale, and the smallest attainable q, and the fit is validated
  against the sampled p-values in `tests/test_null_model.py` (disagreement
  bounded, not asserted). The exhaustive scan remains O(m); the fitted tail is
  an approximation to the decoy distribution, not a claim about a compound.

- **`ping` is registered like every other tool, so the tool-coverage guards can
  see it.** It was defined in `msmcp.server` and registered at module scope with
  a bare `@mcp.tool()`, the only tool outside the `register_tools(mcp)`
  convention the rest of the surface follows. Every guard that discovers tools
  by calling `register_tools` therefore missed it: the evaluation notebook's
  `EXPECTED_TOOLS` cross-check, `test_eval_notebook.py`'s "a registered tool is
  never exercised" assertion, and `test_tool_schemas.py`'s signature/model
  comparison all skipped it while `README.md` claimed the notebook fails if any
  registered tool is unexercised. `ping` and `PingResponse` now live in
  `msmcp/tools/system.py` behind `register_tools`, the notebook exercises
  `ping`, and `test_tool_schemas.py` names the one tool with no input model
  rather than skipping it. The published surface is unchanged: same 13 tools,
  same names, descriptions and annotations.

- **The installed SDK's Tasks limitation is asserted, not assumed.**
  `ARCHITECTURE.md` and `README.md` justify MSMCP's own polling tool with the
  claim that the installed `mcp` defines the Tasks types but omits `tasks/get`,
  `tasks/result` and `tasks/cancel` from its request unions. Nothing tested it,
  so an SDK upgrade could have falsified three maintained documents with no
  failing check. `tests/test_server_contract.py` now fails when those requests
  appear in `ClientRequest` or `ServerRequest` — which is also the trigger for
  roadmap issue #7.

- **The isotope envelope is now the exact multinomial expansion, not a
  first-order approximation.** `annotate_isotopes` computes the distribution
  from `∏(Σ aᵢ·x^Δnᵢ)ⁿ` over every element and atom, honouring the
  previously-ignored `max_isotopologue` parameter — now the wire parameter
  `isotopologues` (1–10, default 3) — so `M, M+1, … M+(n-1)` are all reachable
  and an element's full isotope ladder contributes. Two consequences: a
  chlorine- or bromine-rich formula now shows its **M+4** peak (Cl₂ ≈ 9:6:1,
  Br₂ ≈ 1:2:1) instead of being truncated at M+2; and M+2 for light molecules
  is corrected downward, because the old `p₁²/2` term overcounted when a
  dominant isotope had a low count (methane M+2 was ~9.6e-4, now ~5e-6; caffeine
  0.0094 → 0.0089, glucose 0.0147 → 0.0143). M+1 and the monoisotopic mass are
  unchanged.

- **The stale root artefacts are resolved** (audit F9). `MCP server
  configuration.md` is now `docs/mcp-server-configuration.md`, behind a
  provenance header stating that it is a frozen record of the reasoning rather
  than maintained documentation, and the two rendered HTML artefacts are
  relocated to `examples/` and labelled illustrative in the README. The
  `pyproject.toml` `extend-exclude` comment now describes the transcript
  accurately instead of calling it a design log.

  The HTML artefacts are **kept rather than deleted**: the criterion asked for
  their removal on the grounds that they are reproducible outputs, but no
  generator for either file exists in the repository or in the gitignored
  scratch directory, so that premise does not hold. They are one-shot session
  outputs, and relocation out of the repository root — the other option the
  issue offered — is what was done.

- Reports and provenance name the library that actually answered a search. A
  readable library (MSP/NIST text) is labelled as read from disk with its
  format, spectrum count and SHA-256 digest; a path with no reader keeps the
  synthetic fallback and is labelled as synthetic. The banner is no longer a
  fixed warning.

- **The experimental thresholds are parameters, not literals.** The precursor
  acceptance gate, the classical peak-match tolerance, the diagnostic-ion
  window, the SNR bands and the FDR / small-library thresholds now come from the
  named `instrument_class` (default `generic`, which reproduces MSMCP's v1.0
  values exactly). The class and the values actually applied are stated in the
  result — the report body for `validate_precursor`, `compute_cosine` and
  `generate_qc_summary`, and `Provenance.parameters` for `search_library` — so an
  analysis can be re-run under another instrument's assumptions and the
  assumption behind any result is readable from the result itself.

### Added

- Add `CITATION.cff` with author, repository, website and MIT license metadata.
  It asks users to cite the exact release tag or commit and does not invent a DOI.

- **`list_spectra` — a discovery step before loading or searching.** The new
  read-only tool indexes a file's spectra (index, MS level, retention time,
  precursor m/z, peak count) behind an optional MS-level and minimum-peak
  filter, so a caller can find the MS2 candidates in a run instead of guessing a
  spectrum index — the failure mode `search_library` already warns about when it
  is handed spectrum 0 of an LC-MS file. It reads through the same security
  boundary as the other file tools, is capped by `max_spectra`, and reports how
  many spectra it examined, so a truncated listing says so. Exercised by
  `tests/test_io.py` and the evaluation notebook.

- **Ion-mode (polarity) is reported in search results, and mismatches are
  flagged rather than filtered.** The MSP reader parses `Ion_mode` into a real
  `polarity` field on `LibrarySpectrum`, the MGF reader parses `IONMODE` into
  `Spectrum.polarity`, and both readers' providers carry it through (`Spectrum`
  gains a `polarity` field too; mzML reads the positive/negative scan cvParams).
  `search_library` threads the query's
  polarity into the report, adds a **Polarity** column to the hit table, and
  marks any hit whose declared ion mode is opposite the query's. Hits are never
  dropped on polarity: the flag lets a caller decide, and the mismatch counts as
  a caveat, not a filter. Query polarity is also recorded in the search
  provenance.

- **A user-facing front door for the documentation.** The README gains a
  **What you can ask it** section (plain-language questions → the tools that
  answer them), a **Try it in 60 seconds** quick start backed by a shipped
  worked example (`examples/caffeine_library.msp` and
  `examples/caffeine_spectrum.mgf`), and a **Glossary** of the
  mass-spectrometry and MCP terms the document uses. The maintainer-facing
  internals — the foundation-model adapters, the `JobExecutor` interface,
  developer ergonomics and the repository layout — move to a new
  **[DEVELOPING.md](DEVELOPING.md)**, so the README stays the user- and
  agent-facing story. That worked example is executed end to end by
  `tests/test_quickstart_example.py`, so a quickstart that silently stops
  working fails the build.

- **`ARCHITECTURE.md` declares v1.1** — the acceptance criteria for the next
  release, covering the fitted search null (#12), library format coverage (#2)
  and acquisition context (#16). The document is no longer titled for v1.0 and
  its intro no longer frames it as v1.0-only. Declaring the criteria does not
  meet them: the version stays `1.0.0` until a release includes the library
  reader, and `docs/roadmap.md` carries the narrative and the exclusions rather
  than a second copy of the criteria.

- **A maintained roadmap** (`docs/roadmap.md`) — where the repository is, the v1.1 acceptance
  criteria, and what is explicitly not being done. It replaces issue #11, which held the same
  content somewhere with no history, no diff and no review. The board's `Plan` field stays the live
  queue; the document is the narrative and points at the criteria themselves, which live once, in
  `ARCHITECTURE.md`. The version stays `1.0.0` until a release includes the library reader.

- **Instrument-class defaults** — `msmcp.instruments` is the single home for the
  experimental thresholds (precursor tolerance, MS2 and diagnostic-ion windows,
  SNR bands, FDR threshold and small-library floor). Each instrument class
  (generic, orbitrap, tof, ion_trap, triple_quad) documents its own defaults and
  the basis for them, and every tool that applies one takes an `instrument_class`
  argument. Accurate-mass classes express the precursor gate in ppm; unit-
  resolution classes use a dalton window, where a ppm gate would be meaningless.

- **Real spectral-library reader (MSP/NIST text)** — `msmcp.library` reads an
  MSP/NIST-style library (`.msp`, `.msp.gz`) behind a `LibraryProvider`
  interface, and `search_library` searches it for real. `database_file` is
  resolved through the same `SecurityPolicy` as acquisitions (allowed root,
  size limit, read-only) before any open, so a library outside the allowed root
  is refused rather than read. The library is also *probed* before dispatch, so
  a file that is not the format its suffix claims raises `MalformedFileError`
  from the tool call instead of failing a background job — matching the query
  path, which is read before dispatch too. A ground-truth benchmark
  (`tests/test_library_benchmark.py`) reports per-perturbation recovery — m/z
  shift, intensity noise, dropped and added peaks — including a shift beyond
  the matching window that must fail to recover.

- **The evaluation asserts a cumulative context budget.** Section 4.12 of the
  notebook re-drives the audit's representative workflow through the real server
  object (the same `call_tool` / `model_dump_json` path the measurement script
  used), sums every result a host would receive, and requires the total to stay
  within 1.5x the audit's 20,481-byte measurement. A doubling of what a workflow
  costs in context now fails a check instead of going unnoticed.

- **Scientific validation is a first-class artefact, not a claim.**
  [`SCIENTIFIC_VALIDATION.md`](SCIENTIFIC_VALIDATION.md) records, per capability,
  the claim being made, the evidence, the tolerances and their justification, and
  an explicit **VALIDATED / PARTIAL / NOT VALIDATED** status — keeping analytical
  reference calculations, independent software comparisons and experimental
  validation apart. [`VALIDATION_SIMILARITY.md`](VALIDATION_SIMILARITY.md)
  records one bounded, reproducible experiment: MSMCP's `ClassicalScorer`
  compared against `matchms` `CosineGreedy` on a pinned MassBank release
  (release, DOI and SHA-256 fixed; the dataset stays external to the repository)
  plus held-out library-recovery measurement. Similarity is **PARTIAL**;
  statistical significance and FDR remain **NOT VALIDATED**; the scoring-rule
  difference between the two greedy matchers is documented as an open limitation,
  not resolved. `tests/test_spearman.py` guards the tie-aware correlation the
  validation reports, and `make validate-similarity` runs the experiment opt-in
  (`matchms` is never a runtime dependency).

- **Isolated worktrees fail loudly instead of silently testing the wrong
  code.** `tests/conftest.py` aborts collection when `msmcp`, `pytest`, or the
  running interpreter (`sys.prefix`) resolve outside the checkout under test, so
  a run can no longer exercise one revision while importing another's package.
  `.gitignore` ignores local `.worktrees/`, and `AGENTS.md` documents the
  isolated-worktree procedure.

## [1.0.0] - 2026-10-08

The first tagged release. Every acceptance criterion in
[ARCHITECTURE.md](ARCHITECTURE.md) is met, and the release is cut on that basis:
the criteria are a contract, not a claim that no further work exists.

The spectral-library reader is deliberately **not** in this release — it remains
the first v1.1 deliverable (see *Known limitations* in ARCHITECTURE.md), so
`search_library` still generates a synthetic library from the `database_file`
string rather than opening it, and every report says so.

### Added

- **Core server** — an MCP server over stdio (`msmcp.server`, `protocolVersion`
  2025-06-18) exposing 13 tools with titles, annotations, `outputSchema` and
  `structuredContent`, plus a test that fails the build if any parameter reaches
  the wire undocumented.
- **Ingestion** — format dispatch with MSMCP-owned readers for `.mzML`/`.mzML.gz`
  and `.mgf`/`.mgf.gz`; `.imzML` (including its paired `.ibd`) through MassFlow.
  Vendor formats are refused with conversion guidance rather than guessed at.
- **Server-side data references** — payloads stay in the server and cross the
  wire as opaque `ptr:spectrum:<id>` tokens (registration, immutability, byte and
  count ceilings, TTL, namespaces, concurrent access).
- **Provenance** — structured, immutable, JSON-safe records tied to each
  result, so a hit table can be traced back to its inputs and library.
- **Asynchronous execution** — a pluggable `JobExecutor` interface with a local
  asyncio implementation for CPU-bound scans, with status/result/cancel, a
  concurrency cap and TTL sweeping.
- **Spectral scoring contract** — `models/scoring.py` declares `SpectrumScorer`
  (name, `score`, `score_many`) with a `ClassicalScorer` (greedy peak matching)
  and an `EmbeddingScorer` (foundation-model cosine) behind one interface, so the
  scan and its null model do not know which produced a score.
- **Spectral foundation-model adapters** — `SpectralEmbedder` contract with a
  real DreaMS inference backend, an LSM-MS2 adapter gated on a checkpoint, and
  deterministic mocks reachable only under `MSMCP_EMBEDDING_BACKEND=mock`.
- **Security boundary** — every file-reading tool is confined to one allowed root
  (`MSMCP_ALLOWED_ROOT`), with size, reference-count and spectrum-count ceilings;
  escapes, including symlinks pointing outside the root, are rejected.
- **Chemistry tools** — exact-mass and adduct-offset prediction from a fixed
  table of instrument-standard adducts, isotope-pattern annotation, ppm
  validation and QC metrics.
- **Evaluation notebook** — `notebooks/eval_msmcp.ipynb` (`make eval`) runs every
  tool end to end and writes a machine-readable report; the default test run
  stays fast by excluding it.

### Fixed

- **Spectrum scoring was normalised over matched peaks only**, so a spectrum
  sharing a single coincidental peak with the query scored exactly `1.0` —
  indistinguishable from an identical spectrum. Scores are now normalised over
  all peaks in both spectra, and the invariant is asserted.
- **The decoy set was a copy of the target set.** Decoys were built by shuffling
  the `(m/z, intensity)` pair list, which is a no-op for a scorer that sorts or
  hashes peaks, so "target-decoy FDR" compared the target distribution with
  itself. Decoys now permute intensities across the acquired m/z values, and
  spectra without a permutable intensity pattern are counted instead of silently
  reused.
- **Empirical p-values treated ties as significant**, so a spectrum scoring `0.0`
  against a null of mostly zeros was reported as significant. Ties now count, and
  the hit count is printed as `Showing the top N of M hit(s)` rather than a cap
  presented as a total.
- **The FDR branch could not report a hit at all**: the empirical p-value floor
  `1/(n_null + 1)` exceeded the q-value it was testing, and the top-ranked hit is
  charged a Benjamini-Hochberg factor. The null is now drawn at a documented
  multiple of library size, and the report states the null model it used.
- **M+1/M+2 isotope masses used the neutron mass** (1.008665 Da) instead of the
  isotope substitution difference (`¹³C − ¹²C` = 1.003355 Da), placing M+1 about
  5.3 mDa (~18 ppm at m/z 300) too high. Glucose M+1 is now 181.0668, not
  181.0721.
- **`make lint` did not run CI's format check**, so a tree that passed `make lint`
  could still fail the `gate` job — CI runs `ruff format --check .` *first*, and
  the Makefile had no target that checks formatting (`make format` applies it
  rather than verifying it). `make lint` now runs it, so the local lint target
  and CI agree on what "clean" means.

### Changed

- Reports state which half of a search is real: the query spectrum is read from
  disk, while the library is synthetic and says so in a banner ahead of any hit
  table.
- A completed search reports its result **once**. The first poll after the job
  finishes returns the full report; every later poll returns a short digest
  (library size, hit count, top hit) that keeps the synthetic-library warning,
  so a client that keeps polling no longer pulls the whole report into its
  context again. `check_search_status(job_id=..., full_report=True)` re-requests
  the report for a client that no longer has it. The delivery record is bounded
  to the 1024 most recent jobs.
- **`compute_cosine` accepts a server-side reference on either side.** The tool
  previously required both peak lists inline, so an agent that had already
  loaded a spectrum with `load_spectrum` had to push the peaks back through the
  conversation to score it. `query_peaks` / `reference_peaks` are now
  alternatives to `query_reference` / `reference_reference`, with exactly one
  source required per side (`ValidationError` otherwise), a stale or unknown
  handle raising `UnknownReferenceError` instead of scoring zero, and the
  response naming the source of each side. Dereferenced peaks take the same
  code path as inline ones, so both spellings score identically.
- The wire-contract guard in `tests/test_tool_schemas.py` now finds a numeric
  bound nested in an `anyOf` union as well as at the top level. An optional
  parameter (`X | None`) carries its keywords inside the union, so a
  top-level-only lookup would silently stop checking its bounds.
- **The isotope report says which isotope its M row is built from.**
  `annotate_isotopes` anchors each element's envelope on the lightest stable
  isotope, which is also the most abundant one for every tabulated element
  except Fe (⁵⁴Fe 5.85 % vs ⁵⁶Fe 91.75 %) and Se (⁷⁴Se 0.89 % vs ⁸⁰Se
  49.61 %). For those formulas the quoted monoisotopic mass is therefore not
  the IUPAC value — ferrocene reads 184.0179 Da against the IUPAC 186.0132 Da,
  which the same table already prints as `M+2` — and a reader checking a
  proposed formula against a reference mass had no way to know. The report now
  states the convention and names the heavier, most abundant isotope; the
  anchoring itself is unchanged, because showing the lighter isotopologues needs
  rows below `M`, which is a separate decision. Relatedly, the docstring that
  described ⁵⁷Fe as Δn = 4 now names ⁵⁸Fe, matching the table.
