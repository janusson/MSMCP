# Acquisition-aware confidence evidence gap — issue #17

Date: 2026-12-18. Baseline: `origin/main`
`ef7efd1952cda40be3345bb36221ffdc46c4992f`; existing bounded evidence in
`docs/science/acquisition-aware-qc-evidence.md`,
`docs/science/acquisition-evidence-followup.md`,
`validation/background-estimators-17.json` and
`src/msmcp/acquisition_evidence.py`.

**Disposition: RESEARCH ONLY — evidence gap; no confidence/noise/purity model
or production metric is justified by the available data. Owner approved
independent dataset acquisition and a prespecified protocol on 2026-12-18; see
[`independent-dataset-validation-protocol-17-12-51.md`](independent-dataset-validation-protocol-17-12-51.md).**

## Objective

Treat #17 as scientific research: determine what experimental data would be
needed to characterise background noise, fragment detection probability,
acquisition-dependent missingness, collision-energy dependence, transmission
effects and instrument response; check whether adequate public data are
available; conduct experiments only where assumptions and independent
evaluation support them.

## What the committed evidence can and cannot establish

The committed real fixtures are eight processed OpenMS mzML files
(`tests/data/acquisition/`; BSD-3-Clause, upstream commit pinned in
`README.md`). Their declared roles show the boundary of available metadata:

| Fixture | Representation in committed evidence | Relevant metadata | What it cannot establish |
|---|---|---|---|
| `let7.mzML` | centroid | CID 22 eV, isolation ±0.7 m/z, negative polarity, instrument config | No blank/noise-only region, no profile samples, no replicate response curve |
| `yeast.mzML` | centroid/unspecified | generic activation 0 eV, free-text CE 45 without unit, CID term absent | No baseline/noise ground truth or transmission measurement |
| `sparse-conversion.mzML` | unknown | no instrument components; lineage unverified | Cannot support representation or noise estimation |
| `qc-calculator.mzML` | processed | CID 35 eV, scan windows, selected-ion intensity, references tiny.yep/tiny.wiff | Unverified lineage; no blank or replicate noise measurements |
| `ms2-spectra.mzML` | processed | 20 merged source datasets, CID/activation terms, Orbitrap configs | No background ground truth or collision-energy series |
| `precursor-purity.mzML` | processed centroid | Q Exactive, CID 50 eV, isolation/scan windows, `MS:1000465`-style declarations | No independent transmission/purity reference |
| `sage-adapter.mzML` | processed | Q Exactive, CID 25 eV, scan filter/preset/injection terms | No blank/noise model or transmission curve |
| `multiple-precursors.mzML` | processed | mixed CID/ETD/etc., generic activation energies | Unverified lineage; no noise/transmission ground truth |

`validation/background-estimators-17.json` records that synthetic arithmetic
fixtures verify estimator implementation only; its real-fixture section reports
descriptive representation/applicability statuses (centroid/unknown and
insufficient samples), not analytical noise calibration. `src/msmcp/acquisition_evidence.py`
already encodes the correct refusal: centroid peaks are not background samples;
profile data lack a validated noise-only model; observed MS1 window composition
assumes equal transmission and is not isolation purity; source-declared
`MS:1003167` is reported verbatim, not verified.

## Required experimental data (not present in the repository)

To defensibly estimate each quantity, the following data and metadata are
needed:

1. **Background noise model:** raw profile-mode spectra and/or instrument
   blanks across instruments and acquisition modes, with sampling density,
   smoothing/processing history, intensity scale and explicit noise-only regions
   or blank replicates. Centroided peak lists alone cannot identify background.
2. **Fragment detection probability / support:** independent MS/MS annotations
   or reference spectra, replicate acquisitions, blank/interference controls and
   collision-energy series; observation of a peak is not a detection-probability
   measurement.
3. **Acquisition-dependent missingness:** repeated runs and diverse instrument
   classes/methods with absentness recorded as absence, not discarded, plus
   explicit sample preparation and acquisition metadata.
4. **Collision-energy dependence:** declared CE/NCE and activation method with
   controlled or replicated energy series; free-text values without units are
   not sufficient for calibration.
5. **Transmission effects / isolation purity:** an instrument- and m/z-resolved
   transmission/response model or co-isolation reference measurement; static
   isolation window bounds and precursor abundance do not measure transmitted
   charge or purity.
6. **Instrument-dependent response:** instrument model/source/analyser/detector
   declarations plus replicate calibration data; metadata alone does not imply a
   response function.

## Public-source assessment and gaps

Public MS/MS libraries commonly provide processed centroided peak lists and
metadata (often with heterogeneous per-record licensing and sparse acquisition/
processing detail). Those can support spectrum-level coverage and descriptive
QC, but not a calibrated physical noise floor, transmission curve or confidence
probability without independent raw/blank/reference data. Any future external
dataset must record source, licence, retrieval date, SHA-256, instrument/method
metadata, transformations and independent evaluation split outside the
repository; raw/commercial library data must not be committed.

The repository currently has no dataset meeting the above requirements, so no
new real-data experiment was run. Inventing a transmission function or noise
distribution from centroided peaks would manufacture a physical claim rather
than validate one.

## Recommendation and next evidence required

- Keep the bounded descriptive/acquisition-aware evidence and its explicit
  refusal statuses; do not emit numeric SNR, noise floor, purity or confidence.
- Reopen empirical work only when a licensed dataset supplies raw/profile
  blanks or noise-only regions, controlled collision-energy replicates and an
  independent transmission/purity reference; predefine the model, calibration
  and held-out failure criteria before fitting.
- **RESEARCH ONLY / evidence gap**; issue #17 remains open for data collection
  and model validation, not feature implementation.
