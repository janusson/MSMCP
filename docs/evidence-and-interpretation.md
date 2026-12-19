# Evidence and interpretation in MSMCP

MSMCP is a computation server, not an identification engine. Every number it returns is a deterministic measurement over the spectra and parameters you supplied. This page states what each result means, what it does not mean, and how to trace it back to its inputs.

## Tool errors and scientific negatives

Invalid requests, execution failures and unsupported operations return
`isError: true` with a stable structured error (`code`, `category`, sanitized
`field_paths`, input-free `message`, `recovery`); see
[`protocol-error-contract.md`](protocol-error-contract.md). A scientifically
valid negative or absence of evidence — `VALIDATION REJECTED`,
`insufficient_evidence`/`not_comparable` comparability statuses, unsupported
noise-floor applicability, bounded QC coverage — is a normal successful result,
not a protocol error. Hardening did not change scores, evidence semantics or
provenance.

## Scores

- **Classical similarity** returns a value in `[0, 1]` over the supplied query and candidate spectra. It ranks candidates; it is not a probability of correct identification and carries no calibrated false-discovery rate.
- **Embedding similarity** returns the raw signed cosine over model embeddings in `[-1, 1]` under `msmcp.search.similarity.embedding.signed.v1` (owner decision, issue #103). A negative score means anti-correlation/divergence, not a mismatch identifier verdict; it is not a probability, confidence or calibrated error rate. Classical similarity keeps its separate `[0, 1]` contract.
- **No p-values / q-values / FDR** are reported in production search. Significance machinery (`msmcp.models.null_model`) remains available for offline research only.

## Quality control (QC)

QC metrics are descriptive summaries over the provided spectra. They describe the acquisition as measured; they do not certify instrument performance or method validity.

- **Noise-floor applicability** is reported per spectrum by representation:
  a numeric noise floor or `k·MAD` cutoff is not estimated for centroided peak
  lists, profile arrays without a validated noise-only model, or unknown
  representation.
- **Fragment-region observations** count finite-positive centroided peaks with
  `m/z < precursor m/z` only when the precursor is unambiguous. They are
  observations of recorded peaks, not noise-supported authenticity or chemical
  assignment.
- **Precursor isolation evidence** reports observed centroid MS1 window peak
  composition only when an associated prior MS1 scan (explicit `spectrumRef` or
  nearest preceding MS1 with matching stated polarity and ordered finite times)
  and unambiguous derived isolation bounds exist. The reported precursor
  intensity fraction assumes equal MS1 response/transmission across the window
  and is **not isolation purity**; source-declared `MS:1003167` and any
  `MS:1000236` transmission term are reported without independent verification.
  Missing, ambiguous, conflicting and insufficient inputs are reported with
  explicit statuses. See
  `docs/science/acquisition-evidence-followup.md` for definitions and required
  additional data.
- **Background characterization requires declared background samples.**
  Recorded centroid peaks and undeclared profile samples are never treated as a
  background population; the deterministic estimator primitives return
  `not_applicable_*` and no `median + k*scale` threshold. QC reports the
  applicability statuses only, and synthetic estimator comparison is software
  validation, not instrument-noise validation
  (`validation/background-estimators-17.json`).
- **Diagnostic coincidence detail is separate from support.** Mass error,
  intensity fraction, applicability and acquisition context are reported per
  nearest observed coincidence; without a declared background model, background
  support is explicitly not evaluated and no identification is implied.
- **Isolation interference reports observed other peaks in the declared window.**
  Counts, observed intensity fraction and nearest-other-peak distance are
  window-occupancy observations under an equal-transmission assumption, not
  transmitted-ion purity.

## Calibration and comparability

`assess_acquisition_comparability` is a pure numerical tool over explicit
anchors, residuals and declared acquisition profiles; it does not read files,
mutate spectra or silently recalibrate data. Mass and retention-time fits require
sufficient independent anchors (OLS/Huber, with conditioning, duplicate,
monotonicity and extrapolation refusals); fitted-anchor and held-out validation
residuals are reported separately, and a training-improved/held-out-not-improved
diagnostic is labelled as a diagnostic rather than statistical proof.

Comparability is split into mass, retention-time and acquisition-context
dimensions. Each provided residual list yields an **observed residual range**
(`min` to `max`) compared against externally declared tolerances; it is **not a
confidence interval** and has no assumed coverage probability. Overall status is
precedence-based, not a score, and insufficient or invalid evidence is returned
as an explicit status rather than a weak number.

## Provenance

Every derived object carries an immutable record: operation, parameters, source file (with reader backend and digest), parent references, software and model versions. Use it to reproduce a result or audit a claim.

## Limitations

- Search is exhaustive and linear in library size; large libraries take time.
  Displayed hits are bounded to the top 20, while report, summary and provenance
  retain the full ranked candidate count.
- Library search ranks candidates; it does not identify compounds.
- Synthetic decoy permutations cannot establish wrong-compound calibration.
- Optional imaging (imzML) requires the `imaging` extra; MS-Numpress decoding
  requires the `numpress` extra; SMILES conversion requires the `chem` extra;
  embedding methods require their optional model backend/checkpoint.
- `search_library` validates libraries according to
  `MSMCP_LIBRARY_VALIDATION_MODE`: the default `cached` mode reuses
  content-bound receipts and falls back to a first-record probe on a miss, so
  later-record corruption can fail the background scan; `strict` performs a
  full pre-dispatch parse (cold latency proportional to library size) and fails
  before dispatch. Post-scan content recheck catches endpoint mutation, not a
  mutation restored before the check. See [`upgrading.md`](upgrading.md).
- Matching-rule alternatives, MassFlow reader migration, MCP Tasks, LSM-MS2
  weights, calibrated significance and Analytical Data Exchange adoption are
  deferred as recorded in [`roadmap.md`](roadmap.md).

## Where the science is documented

- `VALIDATION_SIGNIFICANCE.md` — why significance was withdrawn and what would restore it.
- `SCIENTIFIC_VALIDATION.md` — opt-in validation harness and external datasets.
- `ARCHITECTURE.md` — acceptance criteria for v1.0 and v1.1.

*Software tests verify behaviour; they do not establish analytical correctness. Keep the two separate.*