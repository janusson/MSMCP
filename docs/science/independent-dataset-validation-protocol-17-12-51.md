# Prespecified protocol for independent acquisition dataset validation (#17, #12, #51)

Owner authorization: **2026-12-18** — acquisition of independent blank/profile/
entrapment datasets and prespecified validation protocols approved. This
document defines the protocol before any dataset is acquired or inspected; no
dataset has been downloaded or committed by this workstream. Production
statistical significance, confidence, noise-floor and isolation-purity claims
remain disabled.

## Scope and non-negotiable boundaries

- Applies to scientific research for issue #17 (acquisition-aware confidence)
  and issues #12/#51 (null-model calibration), not production feature work.
- Datasets must be public or appropriately licensed for the declared use,
  remain outside the repository, and record exact provenance/licence/SHA-256.
  Do not acquire or use MassPilot/private/proprietary algorithms or associated
  datasets; do not commit NIST/METLIN/mzCloud/Wiley or other per-seat licensed
  spectra.
- Synthetic data may test implementation correctness only; it cannot establish
  real-world calibration or instrument behavior.
- Pre-register the hypothesis, splits, baselines, metrics and stopping rules
  below before examining held-out outcomes. Negative results are acceptable and
  must be preserved.
- No model or contract is adopted merely to remove a q-value floor or to report
  a confidence/noise/purity number.

## Dataset acquisition manifest (required before analysis)

For each dataset/partition record in a public manifest (data stays local):

1. Dataset name, source URL/DOI/release, retrieval date, contact/citation.
2. Licence identifier and redistribution/use constraints verified at source;
   whether files may be committed (default: no).
3. Exact file list, sizes, SHA-256 digests, format/reader version, and any
   transformation applied.
4. Experiment/instrument metadata: instrument model/configuration/components,
   ion source, analyser/detector, polarity, scan mode, representation
   (centroid/profile/unknown), collision energy/activation method and units,
   isolation window/target/offsets, retention-time source/unit.
5. For #17: blank/noise-only runs, raw profile samples with sampling density and
   processing history, replicate acquisitions, controlled collision-energy
   series, independent MS/MS annotations, and any transmission/response or
   co-isolation reference measurements.
6. For #12/#51: entrapment/known-absent compounds guaranteed absent from the
   target library, independent acquisition batches/laboratories, identity-
   disjoint query/reference splits, precursor context, and how decoys were
   generated or selected.
7. Predefined splits: calibration/development, validation and untouched
   held-out test; splits separated by compound identity, acquisition batch and
   laboratory where available. Leakage checks (exact/near-duplicate spectra,
   shared InChIKey connectivity blocks, shared source files) recorded.

## #17 acquisition-aware confidence protocol

**Hypotheses to test only where data support them:**

- **H17a background model:** with blank/noise-only profile data across declared
  instruments, a per-spectrum noise statistic (median + k·MAD or validated
  alternative) is calibrated and transfers to held-out blanks/spectra.
- **H17b fragment support:** post-collision fragment observations separate from
  background/interference with controlled false-positive behavior on blank and
  interference controls, across declared collision energies.
- **H17c isolation purity/transmission:** declared isolation geometry plus raw
  co-isolation/transmission reference data support a validated transmission
  model; if not, report only observed window composition and refuse purity.

**Predeclared evaluation:** define k/model/parameters on calibration data only;
evaluate on held-out batches; report calibration curves, false-positive rates
at prespecified cutoffs, uncertainty intervals, instrument/CE transfer and
failure cases. Report insufficient-data statuses rather than imputing a model.
Acceptance for a claim requires held-out calibration and independent reference
agreement; otherwise retain descriptive-only status and document the gap.

## #12 / #51 null-model and entrapment protocol

**Primary endpoints (predeclared, per query and batch):**

1. Empirical false-positive/false-discovery rate at prespecified nominal
   thresholds (including q ≤ 0.05, 0.10) on independent entrapment/known-absent
   compounds, with uncertainty intervals and power/true-discovery reporting.
2. Held-out calibration of fitted vs empirical survival across the full upper
   score range, including score ≥ 0.3, 0.5 and near 1, and super-uniformity at
   α ∈ {0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5}.
3. Attainable q floor at documented library scales up to 100,000 spectra, with
   sample-size/uncertainty budget explicitly derived.
4. Transfer across acquisition batch/laboratory, polarity, precursor gate and
   score-density strata; report failure rather than tuning on held-out data.
5. Target–decoy exchangeability measurements if any decoy-based estimator is
   proposed, including structural-analog/shared-fragment ratios.

**Candidate null hypotheses (only after data are acquired):** context-conditioned
nulls (precursor tolerance, polarity, peak density, instrument/activation),
hierarchical/multiplicity-aware calibration, and target–decoy or entrapment
estimators with prespecified inputs. A model may be considered only if held-out
empirical counts track predicted tails across the whole range and entrapment
FDR is controlled; otherwise record a negative result and keep production
significance disabled.

## Stop rules and deliverables

- Stop and report an evidence gap if licence/provenance cannot be verified, if
  required blanks/profile/transmission/entrapment controls are absent, or if the
  dataset cannot be held out independently.
- Deliverable for each acquired dataset: manifest, immutable analysis script
  and result JSON (committed receipts, dataset outside repo), limitations,
  negative/positive findings, and a disposition (adopt candidate for review,
  revise, reject or defer). No production change follows from an experimental
  result without explicit owner approval.
